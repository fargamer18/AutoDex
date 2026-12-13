import csv, pathlib
import torch
from PIL import Image
from torchvision.transforms import v2 as T

# Optional extra output trained on many cars outside the catalogue. The server treats it as "not recognised".
OTHER = "_other"
MEAN, STD = (0.485, 0.456, 0.406), (0.229, 0.224, 0.225)


def load_split(root, split):
    if pathlib.Path(root).resolve().name in ("street", "fresh"): raise PermissionError("sealed final-evaluation set; never for training, tuning or calibration")
    return [r for r in csv.DictReader((pathlib.Path(root) / "split.csv").open()) if split is None or r["split"] == split]


def letterless(im, size):
    """Deployment preprocessing: plain bilinear resize to size x size. Must match server/src/vision.rs."""
    return im.resize((size, size), Image.BILINEAR)


class Cars(torch.utils.data.Dataset):
    """view: 'full' = whole photo as a user submits it; 'box' = detector crop; 'mix' = training."""
    def __init__(s, root, rows, classes, size=224, view="full"):
        s.root, s.rows, s.size, s.view = pathlib.Path(root), rows, size, view
        s.idx = {c: i for i, c in enumerate(classes)}
        s.aug = T.Compose([T.RandomResizedCrop(size, scale=(0.45, 1), ratio=(0.7, 1.45)), T.RandomHorizontalFlip(),
                           T.TrivialAugmentWide(), T.RandomGrayscale(0.05)])
        s.fin = T.Compose([T.PILToTensor(), T.ToDtype(torch.float32, scale=True), T.Normalize(MEAN, STD)])
        s.erase = T.RandomErasing(0.2)

    def __len__(s): return len(s.rows)

    def __getitem__(s, i):
        r = s.rows[i]; im = Image.open(s.root / r["path"]).convert("RGB")
        train = s.view == "mix"
        if s.view == "box" or (train and torch.rand(()) < 0.6):
            x0, y0, x1, y1 = map(float, r["box"].split()); mx, my = .06 * (x1 - x0), .06 * (y1 - y0)
            im = im.crop((int(max(0, x0 - mx)), int(max(0, y0 - my)), int(min(im.width, x1 + mx)), int(min(im.height, y1 + my))))
        x = s.fin(s.aug(im) if train else letterless(im, s.size))
        return (s.erase(x) if train else x), s.idx.get(r["class"], -1)
