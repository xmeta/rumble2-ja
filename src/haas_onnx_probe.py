"""A tiny, model-free CPU inference check for the standalone Haas candidate."""
from __future__ import annotations


def identity_model() -> bytes:
    """ONNX IR 8/opset 13, one float32[1] Identity; no onnx exporter needed."""
    def field(number, value):
        assert number < 16
        if isinstance(value, int):
            assert 0 <= value < 128
            return bytes((number << 3, value))
        if isinstance(value, str):
            value = value.encode("ascii")
        assert len(value) < 128
        return bytes((number << 3 | 2, len(value))) + value

    def value_info(name):
        shape = field(1, field(1, 1))
        tensor_type = field(1, 1) + field(2, shape)
        return field(1, name) + field(2, field(1, tensor_type))

    node = field(1, "x") + field(2, "y") + field(4, "Identity")
    graph = field(1, node) + field(2, "smoke") + field(11, value_info("x")) + field(12, value_info("y"))
    return field(1, 8) + field(7, graph) + field(8, field(2, 13))


def probe_identity() -> str:
    import numpy as np
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = options.inter_op_num_threads = 1
    session = ort.InferenceSession(identity_model(), sess_options=options,
                                   providers=["CPUExecutionProvider"])
    (out,) = session.run(["y"], {"x": np.array([3.25], dtype=np.float32)})
    if session.get_providers() != ["CPUExecutionProvider"] or out.dtype != np.float32 or out.tolist() != [3.25]:
        raise RuntimeError("ONNX CPU Identity result differs from expectation")
    return ort.__version__
