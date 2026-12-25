"""Revision-specific indexed surfaces in canonical voxel coordinates."""
import gzip
import struct
from io import BytesIO
from threading import Lock

import numpy as np
from scipy import ndimage
from skimage.measure import marching_cubes
from fastapi import HTTPException

from app.review import masks
from object_storage import open_object, put


_generation = Lock()
LIMIT = 32 * 1024 * 1024


def bounds(mask):
    box = []
    for axes in ((1, 2), (0, 2), (0, 1)):
        indices = np.flatnonzero(mask.any(axis=axes))
        if not indices.size:
            return None
        box.append(slice(indices[0], indices[-1] + 1))
    return tuple(box)


def append_surface(output, region, mask, offset, step, spacing=None):
    pad=3
    scale=np.ones(3)
    if spacing is not None:
        pitch=.75 if region else 1.5
        shape=np.array(mask.shape)
        target=np.maximum(2,np.rint((shape-1)*spacing/pitch).astype(int)+1)
        target[shape==1]=1
        if np.prod(target,dtype=float)<18000000 and np.all(target<4096):
            sample=ndimage.zoom(mask.astype(np.float32),target/shape,order=1)
            if sample.max()>.5:
                scale=np.maximum(shape-1,1)/np.maximum(target-1,1)
                mask=sample
                step=1
    padded=np.pad(mask,pad)
    field=ndimage.gaussian_filter(padded.astype(np.float32),0.55 if region else 1.0)
    if field.max()<=0.5:
        field=padded
    vertices, faces, _, _ = marching_cubes(field,0.5,step_size=step)
    while len(faces)>150000 and not region and step<6:
        step+=1
        vertices, faces, _, _ = marching_cubes(field,0.5,step_size=step)
    if len(vertices)>30:
        from scipy.sparse import coo_matrix
        edges=faces[:,[0,1,2,1,2,0]].reshape(-1,2)
        adj=coo_matrix((np.ones(len(edges),dtype=np.float32),edges.T),shape=(len(vertices),)*2).tocsr()
        degree=np.maximum(np.asarray(adj.sum(axis=1)),1)
        for weight in [0.45,-0.46]*8:
            vertices+=weight*(adj@vertices/degree-vertices)
    if output.tell() + 12 + vertices.nbytes + faces.size * 4 > LIMIT:
        raise HTTPException(413, "Surface too complex. Use the slice views.")
    vertices=(vertices-pad)*scale+np.asarray(offset)
    output.write(struct.pack("<III", region, len(vertices), faces.size))
    output.write(vertices.astype("<f4", copy=False).tobytes())
    output.write(faces.astype("<u4", copy=False).tobytes())


def generate(revision,spacing=None):
    liver, lesions = masks(revision)
    output = BytesIO()
    box = bounds(liver)
    if box:
        part = liver[box]
        step = 2 if part[::2, ::2, ::2].any() else 1
        append_surface(output, 0, part, [s.start for s in box], step,spacing)
    box = bounds(lesions)
    if box:
        labels, count = ndimage.label(lesions[box], structure=np.ones((3, 3, 3)))
        if count > 2048:
            raise HTTPException(413, "Too many surfaces. Use the slice views.")
        for region, sub in enumerate(ndimage.find_objects(labels), 1):
            offset = [a.start + b.start for a, b in zip(box, sub)]
            append_surface(output, region, labels[sub] == region, offset, 1,spacing)
    if not output.tell():
        raise HTTPException(422, "No saved surfaces for this revision.")
    return gzip.compress(output.getvalue(), compresslevel=1)


def surfaces(revision,display=None):
    key = revision.prefix + "surfaces-v2.gz"
    with _generation:
        try:
            body, _ = open_object(key)
        except FileNotFoundError:
            display=display or {}
            scale={"mm":1,"meter":1000,"micron":.001}.get(display.get("X-Unit","mm"))
            spacing=np.fromstring(display["X-Spacing"],sep=",")*scale if scale and "X-Spacing" in display else None
            data = generate(revision,spacing)
            put(key, BytesIO(data))
            return data
        with body:
            return body.read()
