from __future__ import annotations

import hashlib
import math
import struct
from collections import Counter
from pathlib import Path
from typing import Any

import numpy as np
import onnx
from onnx import AttributeProto, GraphProto, TensorProto, ValueInfoProto, numpy_helper

from engine.crypto.hashing import hash_file
from engine.crypto.jcs import canonicalize
from engine.crypto.merkle import MerkleTree
from engine.model_audit.models import (
    ModelDiffReport,
    ModelIdentityReport,
    PreprocessSpec,
    TensorSpec,
)

_MAX_SAFE_INT = (1 << 53) - 1


def _safe_int(val: int) -> int | dict[str, str]:
    if -_MAX_SAFE_INT <= val <= _MAX_SAFE_INT:
        return int(val)
    return {"__int64__": str(val)}


def _safe_float(val: float) -> float | dict[str, str]:
    f = float(val)
    if math.isfinite(f):
        return f
    return {"__f64_bits__": struct.pack("!d", f).hex()}


def _safe_bytes_text(raw: bytes) -> str | dict[str, str]:
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return {"__bytes_hex__": raw.hex()}


def _extract_tensor_spec(vi: ValueInfoProto) -> TensorSpec:
    elem_type = 0
    shape: list[int | str] = []
    if vi.type.WhichOneof("value") == "tensor_type":
        tt = vi.type.tensor_type
        elem_type = int(tt.elem_type)
        if tt.HasField("shape"):
            for dim in tt.shape.dim:
                if dim.dim_param:
                    shape.append(str(dim.dim_param))
                else:
                    shape.append(int(dim.dim_value))
    return TensorSpec(name=str(vi.name), elem_type=elem_type, shape=shape)


def _canonicalize_tensor_proto(t: TensorProto) -> dict[str, Any]:
    arr = np.ascontiguousarray(numpy_helper.to_array(t))
    return {
        "name": str(t.name),
        "data_type": int(t.data_type),
        "dims": [int(d) for d in arr.shape],
        "sha256": hashlib.sha256(arr.tobytes()).hexdigest(),
    }


def _canonicalize_attribute(
    attr: AttributeProto,
    *,
    scope: str,
    op_counter: Counter[str],
    init_digests: dict[str, str],
    init_shapes: dict[str, list[int]],
    init_dtypes: dict[str, int],
    param_counter: list[int],
) -> dict[str, Any]:
    atype = int(attr.type)
    value: Any

    if atype == AttributeProto.FLOAT:
        value = _safe_float(attr.f)
    elif atype == AttributeProto.INT:
        value = _safe_int(attr.i)
    elif atype == AttributeProto.STRING:
        value = _safe_bytes_text(attr.s)
    elif atype == AttributeProto.TENSOR:
        value = _canonicalize_tensor_proto(attr.t)
    elif atype == AttributeProto.GRAPH:
        value = _canonicalize_graph(
            attr.g,
            scope=f"{scope}.{attr.name}",
            is_root=False,
            op_counter=op_counter,
            init_digests=init_digests,
            init_shapes=init_shapes,
            init_dtypes=init_dtypes,
            param_counter=param_counter,
        )
    elif atype == AttributeProto.FLOATS:
        value = [_safe_float(v) for v in attr.floats]
    elif atype == AttributeProto.INTS:
        value = [_safe_int(v) for v in attr.ints]
    elif atype == AttributeProto.STRINGS:
        value = [_safe_bytes_text(v) for v in attr.strings]
    elif atype == AttributeProto.TENSORS:
        value = [_canonicalize_tensor_proto(t) for t in attr.tensors]
    elif atype == AttributeProto.GRAPHS:
        value = [
            _canonicalize_graph(
                g,
                scope=f"{scope}.{attr.name}[{idx}]",
                is_root=False,
                op_counter=op_counter,
                init_digests=init_digests,
                init_shapes=init_shapes,
                init_dtypes=init_dtypes,
                param_counter=param_counter,
            )
            for idx, g in enumerate(attr.graphs)
        ]
    elif atype == AttributeProto.TYPE_PROTO:
        value = {"type_proto_sha256": hashlib.sha256(attr.tp.SerializeToString()).hexdigest()}
    elif atype == AttributeProto.TYPE_PROTOS:
        value = [
            {"type_proto_sha256": hashlib.sha256(tp.SerializeToString()).hexdigest()}
            for tp in attr.type_protos
        ]
    elif atype == AttributeProto.SPARSE_TENSOR:
        value = {
            "sparse_tensor_sha256": hashlib.sha256(
                attr.sparse_tensor.SerializeToString()
            ).hexdigest()
        }
    elif atype == AttributeProto.SPARSE_TENSORS:
        value = [
            {"sparse_tensor_sha256": hashlib.sha256(st.SerializeToString()).hexdigest()}
            for st in attr.sparse_tensors
        ]
    else:
        value = {"raw_sha256": hashlib.sha256(attr.SerializeToString()).hexdigest()}

    return {"name": str(attr.name), "type": atype, "value": value}


def _canonicalize_graph(
    graph: GraphProto,
    *,
    scope: str,
    is_root: bool,
    op_counter: Counter[str],
    init_digests: dict[str, str],
    init_shapes: dict[str, list[int]],
    init_dtypes: dict[str, int],
    param_counter: list[int],
) -> dict[str, Any]:
    # Extract initializers: record weights into weight ledger; record only metadata in AST
    # so mutating a float32 weight does NOT falsely trigger `graph_ast_changed`.
    init_meta: list[dict[str, Any]] = []
    for init in sorted(graph.initializer, key=lambda x: str(x.name)):
        arr = np.ascontiguousarray(numpy_helper.to_array(init))
        shape = [int(d) for d in arr.shape]
        dtype_int = int(init.data_type)
        key = str(init.name) if is_root else f"{scope}::{init.name}"
        init_digests[key] = hashlib.sha256(arr.tobytes()).hexdigest()
        init_shapes[key] = shape
        init_dtypes[key] = dtype_int
        param_counter[0] += int(arr.size)
        init_meta.append({"name": str(init.name), "shape": shape, "dtype": dtype_int})

    nodes_ast: list[dict[str, Any]] = []
    for node_idx, node in enumerate(graph.node):
        op_type = str(node.op_type)
        op_counter[op_type] += 1
        node_scope = f"{scope}/node[{node_idx}]:{op_type}"
        attrs = [
            _canonicalize_attribute(
                attr,
                scope=node_scope,
                op_counter=op_counter,
                init_digests=init_digests,
                init_shapes=init_shapes,
                init_dtypes=init_dtypes,
                param_counter=param_counter,
            )
            for attr in sorted(node.attribute, key=lambda a: str(a.name))
        ]
        nodes_ast.append(
            {
                "op_type": op_type,
                "domain": str(node.domain or "ai.onnx"),
                "inputs": [str(inp) for inp in node.input],
                "outputs": [str(out) for out in node.output],
                "attributes": attrs,
            }
        )

    return {
        "name": str(graph.name),
        "inputs": [_extract_tensor_spec(vi).model_dump(mode="json") for vi in graph.input],
        "outputs": [_extract_tensor_spec(vi).model_dump(mode="json") for vi in graph.output],
        "value_info": [
            _extract_tensor_spec(vi).model_dump(mode="json")
            for vi in sorted(graph.value_info, key=lambda v: str(v.name))
        ],
        "initializers": init_meta,
        "nodes": nodes_ast,
    }


def compute_preprocess_digest(preprocess: PreprocessSpec | None) -> str:
    """Compute SHA-256 over the RFC 8785 canonical PreprocessSpec (or sentinel if None)."""
    obj = preprocess.model_dump(mode="json") if preprocess is not None else {"preprocess": None}
    return hashlib.sha256(canonicalize(obj)).hexdigest()


def inspect_onnx_model(
    onnx_path: Path,
    preprocess: PreprocessSpec | None = None,
) -> ModelIdentityReport:
    """Inspect an ONNX file and compute deep AST, subgraph, weight, and composite digests."""
    path = Path(onnx_path)
    if not path.is_file():
        raise FileNotFoundError(f"ONNX model file not found: {path}")

    file_digest = hash_file(path)
    model = onnx.load(str(path), load_external_data=True)

    opset_imports = {
        str(imp.domain or "ai.onnx"): int(imp.version)
        for imp in sorted(model.opset_import, key=lambda x: str(x.domain or "ai.onnx"))
    }

    op_counter: Counter[str] = Counter()
    init_digests: dict[str, str] = {}
    init_shapes: dict[str, list[int]] = {}
    init_dtypes: dict[str, int] = {}
    param_counter = [0]

    canonical_root_graph = _canonicalize_graph(
        model.graph,
        scope="root",
        is_root=True,
        op_counter=op_counter,
        init_digests=init_digests,
        init_shapes=init_shapes,
        init_dtypes=init_dtypes,
        param_counter=param_counter,
    )

    ast_envelope = {
        "ir_version": int(model.ir_version),
        "opset_imports": opset_imports,
        "graph": canonical_root_graph,
    }
    graph_ast_digest = hashlib.sha256(canonicalize(ast_envelope)).hexdigest()

    sorted_init_names = sorted(init_digests.keys())
    if sorted_init_names:
        weight_leaves = [
            canonicalize(
                {
                    "name": name,
                    "sha256": init_digests[name],
                    "shape": init_shapes[name],
                    "dtype": init_dtypes[name],
                }
            )
            for name in sorted_init_names
        ]
        weights_digest = MerkleTree(weight_leaves).root_hex
    else:
        weights_digest = hashlib.sha256(b"empty-weights").hexdigest()

    preprocess_digest = compute_preprocess_digest(preprocess)
    composite_model_id = hashlib.sha256(
        canonicalize(
            {
                "graph_ast_digest": graph_ast_digest,
                "weights_merkle_or_digest": weights_digest,
                "preprocess_digest": preprocess_digest,
            }
        )
    ).hexdigest()

    inputs = [_extract_tensor_spec(vi) for vi in model.graph.input]
    outputs = [_extract_tensor_spec(vi) for vi in model.graph.output]

    return ModelIdentityReport(
        file_sha256=file_digest.sha256,
        file_blake3=file_digest.blake3,
        ir_version=int(model.ir_version),
        opset_imports=opset_imports,
        producer_name=str(model.producer_name or ""),
        graph_ast_digest=graph_ast_digest,
        weights_merkle_or_digest=weights_digest,
        initializer_digests={k: init_digests[k] for k in sorted_init_names},
        initializer_shapes={k: init_shapes[k] for k in sorted_init_names},
        initializer_dtypes={k: init_dtypes[k] for k in sorted_init_names},
        op_histogram=dict(sorted(op_counter.items())),
        node_count=int(sum(op_counter.values())),
        parameter_count=int(param_counter[0]),
        inputs=inputs,
        outputs=outputs,
        preprocess_digest=preprocess_digest,
        composite_model_id=composite_model_id,
    )


def diff_model_identities(
    baseline: ModelIdentityReport,
    candidate: ModelIdentityReport,
) -> ModelDiffReport:
    """Compare two `ModelIdentityReport` instances and pinpoint exact structural/weight diffs."""
    file_hash_changed = (
        baseline.file_sha256 != candidate.file_sha256
        or baseline.file_blake3 != candidate.file_blake3
    )
    graph_ast_changed = baseline.graph_ast_digest != candidate.graph_ast_digest
    weights_changed = baseline.weights_merkle_or_digest != candidate.weights_merkle_or_digest
    preprocess_changed = baseline.preprocess_digest != candidate.preprocess_digest
    opset_changed = baseline.opset_imports != candidate.opset_imports

    base_names = set(baseline.initializer_digests.keys())
    cand_names = set(candidate.initializer_digests.keys())
    added = sorted(cand_names - base_names)
    removed = sorted(base_names - cand_names)
    common = sorted(base_names & cand_names)

    changed_inits = [
        k for k in common if baseline.initializer_digests[k] != candidate.initializer_digests[k]
    ]
    shape_dtype_changed = [
        k
        for k in common
        if baseline.initializer_shapes[k] != candidate.initializer_shapes[k]
        or baseline.initializer_dtypes[k] != candidate.initializer_dtypes[k]
    ]

    all_ops = sorted(set(baseline.op_histogram.keys()) | set(candidate.op_histogram.keys()))
    op_delta: dict[str, int] = {}
    for op in all_ops:
        delta = candidate.op_histogram.get(op, 0) - baseline.op_histogram.get(op, 0)
        if delta != 0:
            op_delta[op] = delta

    identical = not (
        file_hash_changed
        or graph_ast_changed
        or weights_changed
        or preprocess_changed
        or opset_changed
    )

    reasons: list[str] = []
    if graph_ast_changed:
        reasons.append(f"graph AST changed (op_delta={op_delta})")
    if weights_changed:
        reasons.append(
            f"weights changed (modified={changed_inits}, added={added}, removed={removed})"
        )
    if preprocess_changed:
        reasons.append("PreprocessSpec contract changed")
    if opset_changed:
        reasons.append(f"opset changed ({baseline.opset_imports} -> {candidate.opset_imports})")
    if file_hash_changed and not reasons:
        reasons.append("serialized ONNX file digest changed without AST/weight drift")

    summary = (
        "Identical model identity (AST, weights, opset, preprocess, and file digests match)."
        if identical
        else "; ".join(reasons)
    )

    return ModelDiffReport(
        identical=identical,
        file_hash_changed=file_hash_changed,
        graph_ast_changed=graph_ast_changed,
        weights_changed=weights_changed,
        preprocess_changed=preprocess_changed,
        opset_changed=opset_changed,
        changed_initializers=changed_inits,
        added_initializers=added,
        removed_initializers=removed,
        shape_or_dtype_changed_initializers=shape_dtype_changed,
        op_histogram_delta=op_delta,
        summary=summary,
    )
