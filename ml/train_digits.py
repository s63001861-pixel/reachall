"""Train the digit CNN on MNIST with JAX, export to ONNX, for the code reader.

    python ml/train_digits.py --data /path/to/mnist     (four *-ubyte.gz files)
"""
import argparse
import gzip
import os
import sys
import time

import cv2
import jax
import jax.numpy as jnp
import numpy as np
import onnx
import optax
from onnx import TensorProto, helper, numpy_helper

ROOT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "backend")
sys.path.insert(0, ROOT)
OUT = os.path.join(ROOT, "app", "ml")
ap = argparse.ArgumentParser()
ap.add_argument("--data", required=True)
ap.add_argument("--epochs", type=int, default=6)
args = ap.parse_args()


def load(name, skip):
    raw = gzip.open(os.path.join(args.data, name + "-ubyte.gz")).read()
    return np.frombuffer(raw, np.uint8, offset=skip)


Xtr = load("train-images-idx3", 16).reshape(-1, 28, 28)
ytr = load("train-labels-idx1", 8).astype(np.int32)
Xte = load("t10k-images-idx3", 16).reshape(-1, 28, 28)
yte = load("t10k-labels-idx1", 8).astype(np.int32)
rng = np.random.default_rng(0)


def augment(img):
    """Small rotation, zoom, shift, stroke change and blur: phone photos are not MNIST scans."""
    M = cv2.getRotationMatrix2D((13.5, 13.5), rng.uniform(-13, 13), rng.uniform(0.85, 1.12))
    M[0, 1] += rng.uniform(-0.12, 0.12)
    M[:, 2] += rng.uniform(-1.6, 1.6, 2)
    out = cv2.warpAffine(img, M, (28, 28))
    r = rng.random()
    if r < 0.15:
        out = cv2.dilate(out, np.ones((2, 2), np.uint8))
    elif r < 0.35:
        out = cv2.GaussianBlur(out, (3, 3), 0)
    return out


def init(key):
    ks = jax.random.split(key, 5)
    he = jax.nn.initializers.he_normal(in_axis=1, out_axis=0)
    conv = lambda k, o, i: he(k, (o, i, 3, 3))
    return {"c1": conv(ks[0], 16, 1), "b1": jnp.zeros(16), "c2": conv(ks[1], 32, 16), "b2": jnp.zeros(32),
            "c3": conv(ks[2], 64, 32), "b3": jnp.zeros(64),
            "d1": he(ks[3], (96, 64 * 3 * 3)), "e1": jnp.zeros(96), "d2": he(ks[4], (10, 96)), "e2": jnp.zeros(10)}


def net(p, x, key=None):
    for i in "123":
        x = jax.lax.conv_general_dilated(x, p["c" + i], (1, 1), "SAME", dimension_numbers=("NCHW", "OIHW", "NCHW"))
        x = jax.nn.relu(x + p["b" + i][None, :, None, None])
        x = jax.lax.reduce_window(x, -jnp.inf, jax.lax.max, (1, 1, 2, 2), (1, 1, 2, 2), "VALID")
    x = jax.nn.relu(x.reshape(x.shape[0], -1) @ p["d1"].T + p["e1"])
    if key is not None:
        x = x * jax.random.bernoulli(key, 0.7, x.shape) / 0.7
    return x @ p["d2"].T + p["e2"]


BATCH = 128
steps = args.epochs * (len(Xtr) // BATCH)
opt = optax.adamw(optax.cosine_decay_schedule(2e-3, steps), weight_decay=1e-4)
params = init(jax.random.PRNGKey(0))
state = opt.init(params)


@jax.jit
def step(p, s, x, y, k):
    def loss_fn(p):
        target = optax.smooth_labels(jax.nn.one_hot(y, 10), 0.03)
        return optax.softmax_cross_entropy(net(p, x, k), target).mean()
    loss, g = jax.value_and_grad(loss_fn)(p)
    u, s = opt.update(g, s, p)
    return optax.apply_updates(p, u), s, loss


key, t0 = jax.random.PRNGKey(1), time.time()
for ep in range(args.epochs):
    order = rng.permutation(len(Xtr))
    for i in range(len(Xtr) // BATCH):
        idx = order[i * BATCH:(i + 1) * BATCH]
        x = np.stack([augment(Xtr[j]) for j in idx])[:, None].astype(np.float32) / 255
        key, k = jax.random.split(key)
        params, state, loss = step(params, state, x, ytr[idx], k)
    print(f"epoch {ep + 1} loss {float(loss):.3f} {time.time() - t0:.0f}s", flush=True)

nodes, inits, prev = [], [], "image"
add = lambda name, a: inits.append(numpy_helper.from_array(np.asarray(a, np.float32), name))
for i in "123":
    add("c" + i, params["c" + i]); add("b" + i, params["b" + i])
    nodes += [helper.make_node("Conv", [prev, "c" + i, "b" + i], ["conv" + i], pads=[1, 1, 1, 1]),
              helper.make_node("Relu", ["conv" + i], ["relu" + i]),
              helper.make_node("MaxPool", ["relu" + i], ["pool" + i], kernel_shape=[2, 2], strides=[2, 2])]
    prev = "pool" + i
for k in ("d1", "e1", "d2", "e2"):
    add(k, params[k])
nodes += [helper.make_node("Flatten", [prev], ["flat"]),
          helper.make_node("Gemm", ["flat", "d1", "e1"], ["h"], transB=1),
          helper.make_node("Relu", ["h"], ["hr"]),
          helper.make_node("Gemm", ["hr", "d2", "e2"], ["logits"], transB=1)]
graph = helper.make_graph(nodes, "digits", [helper.make_tensor_value_info("image", TensorProto.FLOAT, ["n", 1, 28, 28])],
                          [helper.make_tensor_value_info("logits", TensorProto.FLOAT, ["n", 10])], inits)
model = helper.make_model(graph, opset_imports=[helper.make_opsetid("", 17)], ir_version=9)
onnx.checker.check_model(model)
onnx.save(model, os.path.join(OUT, "digits.onnx"))

# first half of the test split feeds the demo photos; the second half stays for the photo test
np.savez_compressed(os.path.join(OUT, "demo_digits.npz"), x=Xte[:600], y=yte[:600])
print("Saved. Now run ml/evaluate_photos.py")
