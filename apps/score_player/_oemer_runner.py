"""OpenCV 5.x 호환성 패치를 적용한 뒤 oemer.ete를 실행하는 경량 래퍼."""

from __future__ import annotations

import cv2
import numpy as np

_ORIG_HOUGH_LINES_P = cv2.HoughLinesP
_ORIG_DRAW_CONTOURS = cv2.drawContours
_ORIG_CONTOUR_AREA = cv2.contourArea
_ORIG_FILL_POLY = cv2.fillPoly


def _to_i32_contour(cnt):
    arr = np.asarray(cnt)
    if arr.dtype in (np.uint64, np.int64, np.uint32, np.float64):
        return arr.astype(np.int32)
    return arr


def _compat_hough_lines_p(*args, **kwargs):
    res = _ORIG_HOUGH_LINES_P(*args, **kwargs)
    if res is not None and isinstance(res, np.ndarray) and res.ndim == 2 and res.shape[1] == 4:
        return res.reshape(-1, 1, 4)
    return res


def _compat_draw_contours(image, contours, *args, **kwargs):
    fixed = [_to_i32_contour(c) for c in contours]
    return _ORIG_DRAW_CONTOURS(image, fixed, *args, **kwargs)


def _compat_contour_area(contour, *args, **kwargs):
    return _ORIG_CONTOUR_AREA(_to_i32_contour(contour), *args, **kwargs)


def _compat_fill_poly(img, pts, *args, **kwargs):
    fixed = [_to_i32_contour(p) for p in pts]
    return _ORIG_FILL_POLY(img, fixed, *args, **kwargs)


cv2.HoughLinesP = _compat_hough_lines_p
cv2.drawContours = _compat_draw_contours
cv2.contourArea = _compat_contour_area
cv2.fillPoly = _compat_fill_poly

from oemer.ete import main  # noqa: E402

if __name__ == "__main__":
    main()
