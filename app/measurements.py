"""Physical measurements on the saved canonical grid."""
import numpy as np
from scipy import ndimage
from scipy.spatial import ConvexHull, QhullError
from scipy.spatial.distance import cdist


def farthest(points):
    if len(points)>points.shape[1]:
        try:
            points=points[ConvexHull(points).vertices]
        except QhullError:
            pass
    best=-1
    for start in range(0,len(points),128):
        d=cdist(points[start:start+128],points)
        i,j=np.unravel_index(d.argmax(),d.shape)
        if d[i,j]>best:
            best=float(d[i,j])
            delta=points[start+i]-points[j]
    return best,delta


def measure(labels, findings, hu, affine, unit):
    scale={"mm":1,"meter":1000,"micron":0.001}.get(unit)
    for f,box in zip(findings,ndimage.find_objects(labels)):
        if not box:
            continue
        m=labels[box]==f["id"]
        values=hu[box][m]
        f.update(mean_hu=float(values.mean()),sd_hu=float(values.std()),
                 slices=[box[2].start+1,box[2].stop])
        if not scale:
            continue
        axes=affine[:3,:3]*scale
        k=int(m.sum(axis=(0,1)).argmax())
        plane=m[:,:,k]
        p=np.argwhere(plane & ~ndimage.binary_erosion(plane))
        corners=np.unique((p[:,None,:]+np.vstack([np.eye(2),-np.eye(2)])*.5).reshape(-1,2),axis=0)
        coords=corners@axes[:,:2].T
        length,vec=farthest(coords)
        normal=np.cross(axes[:,0],axes[:,1])
        perp=np.cross(normal,vec)
        width=np.ptp(coords@(perp/np.linalg.norm(perp)))
        # Convex hull of voxel centres plus the half-voxel edge midpoints.
        pts=np.argwhere(m & ~ndimage.binary_erosion(m))
        if len(pts)>4:
            try:
                pts=pts[ConvexHull(pts, qhull_options="QJ").vertices]
            except QhullError:
                pass
        cube=np.vstack([np.eye(3),-np.eye(3)])*.5
        diameter,_=farthest((pts[:,None,:]+cube).reshape(-1,3)@axes.T)
        f.update(long_mm=length,short_mm=float(width),max3d_mm=diameter)
    return findings


def included(mask, findings):
    rejected=[f["id"] for f in findings if f["decision"]=="Dismissed"]
    if not rejected:
        return mask
    labels,n=ndimage.label(mask,structure=np.ones((3,3,3)))
    keep=np.ones(n+1,dtype=bool)
    keep[0]=False
    keep[rejected]=False
    return keep[labels]


def rounded(f):
    row=f.copy()
    for key in ("ml","diameter","long_mm","short_mm","max3d_mm","mean_hu","sd_hu"):
        v=row.get(key)
        if v is not None:
            row[key]=round(v,2 if key=="ml" and v<1 else 1)
    return row
