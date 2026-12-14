import numpy as np
import pytest
from PIL import Image

from cli.holdout import FrozenClassifier
from cli.scene_metrics import cluster_interval, decision, summarize
from engine.attacks.pipeline import MISSION_CLASSES
from engine.model_audit.calibration import softmax_logits
from scripts.acquire_floodnet import candidates, IDS, FLOODNET_CLASSES
from scripts.scene_study import DOCS, tensor, session_for, transform, sha


def test_scene_order_and_color():
    cfg = FrozenClassifier.model_validate_json((DOCS/"naip-ap19.v1.frozen.json").read_bytes())
    assert cfg.classes == list(MISSION_CLASSES) == [FLOODNET_CLASSES[i] for i in IDS]
    t = tensor(Image.new("RGB", (256, 256), (255, 127, 0)), cfg.preprocess)
    assert t.shape == (1, 3, 64, 64) and t.dtype == np.float32
    np.testing.assert_allclose(t[0, :, 23, 11], [1, 127/255, 0])


def test_mask_purity_and_center():
    mask = np.full((256, 768), 9, np.uint8)
    mask[128, 128] = 0
    mask[:15, 256:512] = 4
    assert candidates(mask) == {9: [(512, 0, 65536)]}
    mask[:] = 8  # pool is not water
    assert not candidates(mask)
    with pytest.raises(ValueError):
        candidates(np.full_like(mask, 99))


def test_uniform_scores_and_unpredicted_classes():
    report = summarize(np.arange(4), np.zeros((4, 4)))
    assert report["accuracy"] == report["balanced_accuracy"] == .25
    assert report["macro_f1"] == report["weighted_f1"] == .1
    assert report["per_class"][1]["precision"] is None
    assert report["confusion"][1] == [1, 0, 0, 0]
    assert report["brier"] == .75 and report["ece"] == 0
    assert report["top2"] == .5 and report["log_loss"] == pytest.approx(np.log(4))
    assert report["thresholds"][-1]["accuracy"] is None


@pytest.mark.parametrize("labels", [[0,1,2,4], [0,0,0,1], [], [None]*4, [-1,1,2,3]])
def test_bad_labels(labels):
    with pytest.raises(ValueError):
        summarize(labels, np.eye(4))


def test_large_and_invalid_scores():
    z = 10000*np.eye(4)
    assert summarize(np.arange(4), z)["ece"] == 0
    assert summarize(np.roll(np.arange(4), 1), z)["log_loss"] == pytest.approx(10000)
    np.testing.assert_allclose(softmax_logits(z).sum(1), 1.)
    assert softmax_logits(np.eye(4), 2).max() < softmax_logits(np.eye(4)).max()
    with pytest.raises(ValueError):
        summarize(np.arange(4), np.full_like(z, np.inf))


def test_optional_abstention_is_separate_from_argmax():
    rgb = np.full((64, 64, 3), [1, 50, 250], dtype=np.uint8)
    assert decision([100, 0, 0, 0], rgb, .5) is None
    rgb[32:] = 0
    assert decision([0]*4, rgb, .5) is None
    assert decision([0, 100, 0, 0], rgb, .5) == 1
    np.testing.assert_array_equal(transform(Image.fromarray(rgb), "png"), rgb)


def test_one_group_cannot_estimate_geographic_uncertainty():
    assert cluster_interval([True, False], ["a", "a"], 2)["accuracy_95"] is None
    values = cluster_interval([1, 1, 0], ["a", "a", "b"], 2)
    assert values["accuracy_95"] == [0, 1]


def test_reject_wrong_model_identity_and_broken_graph():
    with pytest.raises(ValueError, match="digest"):
        session_for(b"unknown", "0"*64)
    with pytest.raises(Exception, match="protobuf|Protobuf"):
        session_for(b"bad", sha(b"bad"))
