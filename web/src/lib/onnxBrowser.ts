import { canaryInput } from './canaryInput';
import { blake3 } from 'hash-wasm';

export const MAX_ONNX_BYTES = 104_857_600;
export type OnnxErrorCode =
  | 'FILE_TOO_LARGE'
  | 'EXTERNAL_DATA_REJECTED'
  | 'MALFORMED_PROTOBUF'
  | 'HASH_UNAVAILABLE'
  | 'INFERENCE_FAILED';
export class OnnxInspectionError extends Error {
  constructor(
    readonly code: OnnxErrorCode,
    message: string,
  ) {
    super(message);
    this.name = 'OnnxInspectionError';
  }
}
export interface OnnxTensorSpec {
  name: string;
  dtype: number;
  shape: Array<number | string>;
}
export interface OnnxBrowserInspection {
  status: 'INSPECTED';
  sha256: string;
  blake3: string;
  byte_size: number;
  ir_version: number | null;
  opset_imports: Record<string, number>;
  op_histogram: Record<string, number>;
  initializers: OnnxTensorSpec[];
  inputs: OnnxTensorSpec[];
  outputs: OnnxTensorSpec[];
  external_data_status: 'SELF_CONTAINED';
  inference: OnnxCanaryResult;
}
export type OnnxCanaryResult =
  | {
      status: 'SKIPPED';
      reason: string;
      input_signatures: OnnxTensorSpec[];
      output_signatures: OnnxTensorSpec[];
    }
  | {
      status: 'RAN';
      latency_ms: number;
      output_summary: Array<{
        name: string;
        shape: number[];
        min: number;
        max: number;
        mean: number;
      }>;
      self_consistency_max_abs_diff: number;
      perturbations: Array<{ name: string; max_abs_diff: number }>;
    };

type Field = { number: number; wire: number; value: number | Uint8Array };
class Reader {
  position = 0;
  constructor(
    readonly bytes: Uint8Array,
    readonly end = bytes.length,
  ) {}
  varint(): number {
    let value = 0n;
    let shift = 0n;
    for (let i = 0; i < 10; i++) {
      if (this.position >= this.end) throw new Error('truncated varint');
      const byte = this.bytes[this.position++]!;
      value |= BigInt(byte & 0x7f) << shift;
      if ((byte & 0x80) === 0) {
        if (value > BigInt(Number.MAX_SAFE_INTEGER))
          throw new Error('protobuf integer exceeds safe range');
        return Number(value);
      }
      shift += 7n;
    }
    throw new Error('invalid overlong varint');
  }
  next(): Field | null {
    if (this.position >= this.end) return null;
    const tag = this.varint();
    const number = Math.floor(tag / 8);
    const wire = tag & 7;
    if (number < 1) throw new Error('protobuf field number zero');
    if (wire === 0) return { number, wire, value: this.varint() };
    if (wire === 1) {
      if (this.position + 8 > this.end) throw new Error('truncated fixed64');
      const start = this.position;
      this.position += 8;
      return { number, wire, value: this.bytes.subarray(start, this.position) };
    }
    if (wire === 2) {
      const length = this.varint();
      if (length > this.end - this.position)
        throw new Error('truncated length-delimited field');
      const start = this.position;
      this.position += length;
      return { number, wire, value: this.bytes.subarray(start, this.position) };
    }
    if (wire === 5) {
      if (this.position + 4 > this.end) throw new Error('truncated fixed32');
      const start = this.position;
      this.position += 4;
      return { number, wire, value: this.bytes.subarray(start, this.position) };
    }
    throw new Error(`unsupported protobuf wire type ${wire}`);
  }
}
const nested = (field: Field) => new Reader(field.value as Uint8Array);
const string = (field: Field) =>
  new TextDecoder('utf-8', { fatal: true }).decode(field.value as Uint8Array);
function parseStringEntry(bytes: Uint8Array): [string, string] {
  const r = new Reader(bytes);
  let key = '';
  let value = '';
  for (let f; (f = r.next());) {
    if (f.number === 1) key = string(f);
    if (f.number === 2) value = string(f);
  }
  return [key, value];
}
function parseTensor(
  bytes: Uint8Array,
): OnnxTensorSpec & { external: boolean } {
  const r = new Reader(bytes);
  const dims: number[] = [];
  let dtype = 0;
  let name = '';
  let external = false;
  let externalPath = '';
  for (let f; (f = r.next());) {
    if (f.number === 1) {
      if (f.wire === 0) dims.push(Number(f.value));
      else {
        const packed = nested(f);
        while (packed.position < packed.end) dims.push(packed.varint());
      }
    } else if (f.number === 2 && f.wire === 0) dtype = Number(f.value);
    else if (f.number === 8) name = string(f);
    else if (f.number === 13) {
      external = true;
      const [k, v] = parseStringEntry(f.value as Uint8Array);
      if (k === 'location') externalPath = v;
    } else if (f.number === 14 && Number(f.value) === 1) external = true;
  }
  if (external) {
    const path = externalPath.replaceAll('\\', '/');
    throw new OnnxInspectionError(
      'EXTERNAL_DATA_REJECTED',
      `External ONNX tensor data is not accepted${path ? `: ${path}` : ''}.`,
    );
  }
  return { name, dtype, shape: dims, external };
}
function parseDimension(bytes: Uint8Array): number | string {
  const r = new Reader(bytes);
  for (let f; (f = r.next());) {
    if (f.number === 1 && f.wire === 0) return Number(f.value);
    if (f.number === 2) return string(f);
  }
  return 0;
}
function parseValueInfo(bytes: Uint8Array): OnnxTensorSpec {
  const r = new Reader(bytes);
  let name = '';
  let dtype = 0;
  let shape: Array<number | string> = [];
  for (let f; (f = r.next());) {
    if (f.number === 1) name = string(f);
    if (f.number === 2) {
      const type = nested(f);
      for (let tf; (tf = type.next());)
        if (tf.number === 1) {
          const tensor = nested(tf);
          for (let vf; (vf = tensor.next());) {
            if (vf.number === 1 && vf.wire === 0) dtype = Number(vf.value);
            if (vf.number === 2) {
              const sh = nested(vf);
              for (let sf; (sf = sh.next());)
                if (sf.number === 1)
                  shape.push(parseDimension(sf.value as Uint8Array));
            }
          }
        }
    }
  }
  return { name, dtype, shape };
}
function parseAttribute(bytes: Uint8Array, depth: number): void {
  if (depth > 32) throw new Error('nested ONNX graph depth exceeds 32');
  const r = new Reader(bytes);
  for (let f; (f = r.next());) {
    if ((f.number === 5 || f.number === 10) && f.wire === 2)
      parseTensor(f.value as Uint8Array);
    else if ((f.number === 6 || f.number === 11) && f.wire === 2)
      parseGraph(f.value as Uint8Array, {}, [], [], [], depth + 1);
    else if ((f.number === 22 || f.number === 23) && f.wire === 2) {
      /* Sparse tensor payloads are conservatively scanned for the TensorProto external-data field. */ scanForExternalTensorPayload(
        f.value as Uint8Array,
      );
    }
  }
}
function scanForExternalTensorPayload(bytes: Uint8Array): void {
  // SparseTensorProto.values / indices are TensorProto fields 1 and 2.
  const r = new Reader(bytes);
  for (let f; (f = r.next());)
    if ((f.number === 1 || f.number === 2) && f.wire === 2)
      parseTensor(f.value as Uint8Array);
}
function parseNode(
  bytes: Uint8Array,
  ops: Record<string, number>,
  depth: number,
): void {
  const r = new Reader(bytes);
  let op = '';
  const attrs: Uint8Array[] = [];
  for (let f; (f = r.next());) {
    if (f.number === 4) op = string(f);
    if (f.number === 5) attrs.push(f.value as Uint8Array);
  }
  if (op) ops[op] = (ops[op] ?? 0) + 1;
  for (const attr of attrs) parseAttribute(attr, depth);
}
function parseGraph(
  bytes: Uint8Array,
  ops: Record<string, number>,
  initializers: OnnxTensorSpec[],
  inputs: OnnxTensorSpec[],
  outputs: OnnxTensorSpec[],
  depth = 0,
): void {
  if (depth > 32) throw new Error('nested ONNX graph depth exceeds 32');
  const r = new Reader(bytes);
  for (let f; (f = r.next());) {
    if (f.number === 1) parseNode(f.value as Uint8Array, ops, depth);
    if (f.number === 5) {
      const t = parseTensor(f.value as Uint8Array);
      initializers.push({ name: t.name, dtype: t.dtype, shape: t.shape });
    }
    if (f.number === 11) inputs.push(parseValueInfo(f.value as Uint8Array));
    if (f.number === 12) outputs.push(parseValueInfo(f.value as Uint8Array));
  }
}
function prescan(bytes: Uint8Array) {
  const r = new Reader(bytes);
  let ir: number | null = null;
  let graphBytes: Uint8Array | null = null;
  const opsets: Record<string, number> = {};
  for (let f; (f = r.next());) {
    if (f.number === 1 && f.wire === 0) ir = Number(f.value);
    if (f.number === 7) graphBytes = f.value as Uint8Array;
    if (f.number === 8) {
      const entry = nested(f);
      let domain = '';
      let version = 0;
      for (let ef; (ef = entry.next());) {
        if (ef.number === 1) domain = string(ef);
        if (ef.number === 2) version = Number(ef.value);
      }
      opsets[domain || 'ai.onnx'] = version;
    }
  }
  if (!graphBytes) throw new Error('ONNX ModelProto has no graph');
  const op_histogram: Record<string, number> = {};
  const initializers: OnnxTensorSpec[] = [];
  const inputs: OnnxTensorSpec[] = [];
  const outputs: OnnxTensorSpec[] = [];
  parseGraph(graphBytes, op_histogram, initializers, inputs, outputs);
  return {
    ir_version: ir,
    opset_imports: opsets,
    op_histogram,
    initializers,
    inputs,
    outputs,
  };
}
const tensorSignature = (specs: OnnxTensorSpec[]) =>
  specs.map((s) => `${s.name}:${s.dtype}[${s.shape.join(',')}]`).join('|');

async function runCanary(
  bytes: Uint8Array,
  scan: ReturnType<typeof prescan>,
): Promise<OnnxCanaryResult> {
  const supported = scan.inputs.length === 1 ? scan.inputs[0] : undefined;
  const skipped = (reason: string): OnnxCanaryResult => ({
    status: 'SKIPPED',
    reason,
    input_signatures: scan.inputs,
    output_signatures: scan.outputs,
  });
  if (!supported || supported.shape.length !== 4)
    return skipped(
      `Canary image inference requires one 4D image input; found ${tensorSignature(scan.inputs) || 'no inputs'}.`,
    );
  const dims = supported.shape.map((d, i) =>
    typeof d === 'number' && d > 0 ? d : i === 0 ? 1 : 0,
  );
  const nhwc = dims[3] === 3;
  const nchw = dims[1] === 3;
  if (!nhwc && !nchw)
    return skipped(
      `Canary input must have 3 channels in NCHW or NHWC order; found ${tensorSignature(scan.inputs)}.`,
    );
  if (nhwc && nchw)
    return skipped(
      'Ambiguous channel axis. Use a model with an unambiguous RGB layout.',
    );
  if (dims[0] !== 1)
    return skipped('Canary requires batch size one or a dynamic batch.');
  const height = dims[nhwc ? 1 : 2],
    width = dims[nhwc ? 2 : 3];
  if (!height || !width || height > 1024 || width > 1024)
    return skipped(
      'Canary input has dynamic or unsupported spatial dimensions.',
    );
  if (supported.dtype !== 1)
    return skipped(
      `Canary supports float32 image inputs; dtype ${supported.dtype} was found.`,
    );
  try {
    const ort = await import('onnxruntime-web/wasm');
    ort.env.wasm.numThreads = 1;
    const session = await ort.InferenceSession.create(bytes, {
      executionProviders: ['wasm'],
      graphOptimizationLevel: 'basic',
    });
    try {
      const makeInput = (variant: number) =>
        new ort.Tensor(
          'float32',
          canaryInput(height, width, nhwc, variant),
          dims,
        );
      const inputName = session.inputNames[0]!;
      const run = async (variant: number) =>
        session.run({ [inputName]: makeInput(variant) });
      const t0 = performance.now();
      const first = await run(0);
      const latency_ms = Number((performance.now() - t0).toFixed(2));
      const second = await run(0);
      const baseKey = session.outputNames[0]!;
      const base = first[baseKey]!;
      const again = second[baseKey]!;
      const a = base.data as Float32Array;
      const b = again.data as Float32Array;
      if (!a.length || a.length !== b.length)
        return skipped('Empty or inconsistent canary outputs.');
      let consistency = 0;
      for (let i = 0; i < a.length; i++)
        consistency = Math.max(
          consistency,
          Math.abs(Number(a[i]) - Number(b[i])),
        );
      const perturbations = [];
      for (const [name, variant] of [
        ['brightness shift', 1],
        ['deterministic noise', 2],
        ['horizontal blur', 3],
      ] as const) {
        const output = await run(variant);
        const values = output[baseKey]!.data as Float32Array;
        if (a.length !== values.length)
          return skipped('Perturbation changed output size.');
        let diff = 0;
        for (let i = 0; i < a.length; i++)
          diff = Math.max(diff, Math.abs(Number(a[i]) - Number(values[i])));
        perturbations.push({ name, max_abs_diff: Number(diff.toFixed(7)) });
      }
      const output_summary = session.outputNames.map((name) => {
        const v = first[name]!;
        const values = v.data as ArrayLike<number>;
        let min = Infinity,
          max = -Infinity,
          sum = 0;
        for (let i = 0; i < values.length; i++) {
          const n = Number(values[i]);
          min = Math.min(min, n);
          max = Math.max(max, n);
          sum += n;
        }
        return {
          name,
          shape: [...v.dims],
          min: Number(min.toFixed(7)),
          max: Number(max.toFixed(7)),
          mean: Number((sum / Math.max(1, values.length)).toFixed(7)),
        };
      });
      if (
        !Number.isFinite(consistency) ||
        perturbations.some((p) => !Number.isFinite(p.max_abs_diff)) ||
        output_summary.some(
          (o) => ![o.mean, o.min, o.max].every(Number.isFinite),
        )
      )
        return skipped('Canary returned non-finite values.');
      return {
        status: 'RAN',
        latency_ms,
        output_summary,
        self_consistency_max_abs_diff: Number(consistency.toFixed(7)),
        perturbations,
      };
    } finally {
      await session.release();
    }
  } catch (error) {
    return skipped(
      `WASM inference could not run: ${error instanceof Error ? error.message : 'unknown runtime error'}`,
    );
  }
}

export async function inspectOnnxModel(
  input: File | ArrayBuffer | Uint8Array,
): Promise<
  | { ok: true; result: OnnxBrowserInspection }
  | { ok: false; code: OnnxErrorCode; reason: string }
> {
  try {
    const declaredSize =
      input instanceof Uint8Array
        ? input.byteLength
        : input instanceof ArrayBuffer
          ? input.byteLength
          : input.size;
    if (declaredSize > MAX_ONNX_BYTES)
      throw new OnnxInspectionError(
        'FILE_TOO_LARGE',
        `ONNX file exceeds ${MAX_ONNX_BYTES} bytes.`,
      );
    const bytes =
      input instanceof Uint8Array
        ? input
        : input instanceof ArrayBuffer
          ? new Uint8Array(input)
          : new Uint8Array(await input.arrayBuffer());
    if (bytes.byteLength === 0) {
      throw new OnnxInspectionError(
        'MALFORMED_PROTOBUF',
        'The ONNX file is empty. Choose a non-empty .onnx model.',
      );
    }
    const scan = prescan(bytes);
    const hashInput = bytes.slice();
    const sha = await crypto.subtle.digest(
      'SHA-256',
      hashInput.buffer as ArrayBuffer,
    );
    const sha256 = [...new Uint8Array(sha)]
      .map((v) => v.toString(16).padStart(2, '0'))
      .join('');
    const b3 = await blake3(bytes);
    const inference = await runCanary(bytes, scan);
    return {
      ok: true,
      result: {
        status: 'INSPECTED',
        sha256,
        blake3: b3,
        byte_size: bytes.length,
        ...scan,
        external_data_status: 'SELF_CONTAINED',
        inference,
      },
    };
  } catch (error) {
    const code =
      error instanceof OnnxInspectionError
        ? error.code
        : error instanceof DOMException && error.name === 'NotSupportedError'
          ? 'HASH_UNAVAILABLE'
          : 'MALFORMED_PROTOBUF';
    return {
      ok: false,
      code,
      reason:
        error instanceof Error
          ? error.message
          : 'Malformed or unsupported ONNX model.',
    };
  }
}
