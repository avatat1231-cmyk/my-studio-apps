"""PDF/이미지 악보 광학 인식(OMR: oemer 딥러닝 엔진) 및 페이지 병합 모듈."""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Callable, Sequence

import fitz  # PyMuPDF

from apps.score_player.score_model import (
    ScoreData,
    ScoreNote,
    ScoreTrack,
    load_midi_file,
    load_musicxml_file,
)

IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp", ".tif", ".tiff"}
DIGITAL_SCORE_EXTENSIONS = {".mid", ".midi", ".xml", ".musicxml", ".mxl"}


def render_pdf_pages_to_pngs(
    pdf_path: Path | str,
    output_dir: Path,
    *,
    page_indices: Sequence[int] | None = None,
    dpi: int = 240,
) -> list[Path]:
    """PDF 악보의 지정 페이지를 OMR 인식용 고해상도 PNG 이미지로 변환합니다."""
    src = Path(pdf_path)
    output_dir.mkdir(parents=True, exist_ok=True)
    scale = dpi / 72.0
    out_paths: list[Path] = []

    doc = fitz.open(src)
    try:
        targets = list(range(len(doc))) if page_indices is None else list(page_indices)
        for idx in targets:
            if 0 <= idx < len(doc):
                pix = doc[idx].get_pixmap(matrix=fitz.Matrix(scale, scale), alpha=False)
                out_file = output_dir / f"page_{idx + 1:03d}.png"
                pix.save(out_file)
                out_paths.append(out_file)
    finally:
        doc.close()
    return out_paths


def patch_oemer_onnx_models() -> int:
    """oemer ONNX 모델의 ConvTranspose 음수 pads를 output_padding으로 치환해 최신 onnxruntime 호환성을 확보합니다."""
    try:
        import oemer
        import onnx
        from onnx import helper
    except ImportError:
        return 0

    ckpt_dir = Path(oemer.__file__).resolve().parent / "checkpoints"
    if not ckpt_dir.exists():
        return 0

    patched_files = 0
    for onnx_path in ckpt_dir.rglob("*.onnx"):
        model = onnx.load(str(onnx_path))
        changed = False
        for node in model.graph.node:
            if node.op_type != "ConvTranspose":
                continue
            attrs = {a.name: a for a in node.attribute}
            pads_attr = attrs.get("pads")
            strides = list(attrs["strides"].ints) if "strides" in attrs else []
            kernel = list(attrs["kernel_shape"].ints) if "kernel_shape" in attrs else []
            out_pad_attr = attrs.get("output_padding")

            extra_out_pad = [0, 0]
            if pads_attr is not None and len(pads_attr.ints) == 4 and any(v < 0 for v in pads_attr.ints):
                old_pads = list(pads_attr.ints)
                fixed_pads = []
                for idx, v in enumerate(old_pads):
                    if v < 0:
                        extra_out_pad[idx % 2] += -v
                        fixed_pads.append(0)
                    else:
                        fixed_pads.append(v)
                del pads_attr.ints[:]
                pads_attr.ints.extend(fixed_pads)
                changed = True
            elif (
                strides == [2, 2]
                and kernel == [1, 1]
                and pads_attr is not None
                and list(pads_attr.ints) == [0, 0, 0, 0]
                and out_pad_attr is None
            ):
                # 이전에 pads=[0,0,-1,-1]이 [0,0,0,0]으로만 보정된 경우 output_padding=[1,1] 복원
                extra_out_pad = [1, 1]
                changed = True

            if any(v > 0 for v in extra_out_pad):
                if out_pad_attr is not None:
                    cur = list(out_pad_attr.ints)
                    merged = [cur[i] + extra_out_pad[i] for i in range(2)]
                    del out_pad_attr.ints[:]
                    out_pad_attr.ints.extend(merged)
                else:
                    node.attribute.append(helper.make_attribute("output_padding", extra_out_pad))
                changed = True

        if changed:
            onnx.save(model, str(onnx_path))
            patched_files += 1
    return patched_files


def run_oemer_on_image(
    image_path: Path,
    output_dir: Path,
    *,
    use_tf: bool = False,
) -> Path:
    """단일 악보 이미지에 대해 oemer 딥러닝 OMR을 실행하고 생성된 MusicXML 경로를 반환합니다."""
    patch_oemer_onnx_models()
    output_dir.mkdir(parents=True, exist_ok=True)

    # Windows OpenCV(cv2.imread)는 한글 경로를 읽지 못하므로, 작업 폴더(cwd) 기준 ASCII 상대 경로로 실행
    local_img = output_dir / "input.png"
    if image_path.suffix.lower() == ".png":
        shutil.copy2(image_path, local_img)
    else:
        from PIL import Image

        with Image.open(image_path) as im:
            im.convert("RGB").save(local_img, format="PNG")

    out_sub = output_dir / "out"
    out_sub.mkdir(parents=True, exist_ok=True)

    import os

    cmd = [
        sys.executable,
        "-m",
        "apps.score_player._oemer_runner",
        "input.png",
        "-o",
        "out",
    ]
    env = os.environ.copy()
    proj_root = str(Path(__file__).resolve().parent.parent.parent)
    existing_pp = env.get("PYTHONPATH", "")
    env["PYTHONPATH"] = f"{proj_root}{os.pathsep}{existing_pp}" if existing_pp else proj_root

    no_window = getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)
    proc = subprocess.run(
        cmd,
        cwd=str(output_dir),
        env=env,
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        creationflags=no_window,
    )
    if proc.returncode != 0:
        err_tail = (proc.stderr or proc.stdout or "").strip()[-400:]
        raise RuntimeError(f"OMR 인식 실패 (코드 {proc.returncode}):\n{err_tail}")

    candidates = sorted(out_sub.glob("*.musicxml")) + sorted(out_sub.glob("*.xml"))
    if not candidates:
        raise RuntimeError("OMR이 완료되었으나 MusicXML 결과 파일이 생성되지 않았습니다.")
    return candidates[0]


def merge_scores_sequentially(scores: Sequence[ScoreData], title: str) -> ScoreData:
    """여러 페이지의 ScoreData를 시간순으로 이어 하나의 ScoreData로 병합합니다."""
    if not scores:
        return ScoreData(title=title)
    if len(scores) == 1:
        s = scores[0]
        s.title = title
        return s

    merged_tracks: list[ScoreTrack] = []
    time_offset = 0.0
    base_bpm = scores[0].bpm

    for page_score in scores:
        for idx, tr in enumerate(page_score.tracks):
            while len(merged_tracks) <= idx:
                ch = len(merged_tracks) % 15
                if ch >= 9:
                    ch += 1
                merged_tracks.append(
                    ScoreTrack(
                        name=tr.name or f"파트 {len(merged_tracks) + 1}",
                        channel=ch,
                        program=tr.program,
                        notes=[],
                    )
                )
            for n in tr.notes:
                merged_tracks[idx].notes.append(
                    ScoreNote(
                        pitch=n.pitch,
                        start_sec=n.start_sec + time_offset,
                        duration_sec=n.duration_sec,
                        velocity=n.velocity,
                    )
                )
        time_offset += page_score.total_duration_sec + 0.5

    for tr in merged_tracks:
        tr.notes.sort(key=lambda n: (n.start_sec, n.pitch))

    return ScoreData(title=title, bpm=base_bpm, tracks=merged_tracks)


def recognize_sheet_music(
    file_path: Path | str,
    *,
    page_indices: Sequence[int] | None = None,
    status_cb: Callable[[str], None] | None = None,
    progress_cb: Callable[[int, int], None] | None = None,
) -> tuple[ScoreData, list[bytes]]:
    """PDF, 이미지, 또는 MIDI/MusicXML 파일을 읽어 (ScoreData, 미리보기 PNG 바이트 목록)을 반환합니다."""
    src = Path(file_path)
    ext = src.suffix.lower()

    if ext in (".mid", ".midi"):
        if status_cb:
            status_cb("MIDI 파일을 불러오는 중...")
        return load_midi_file(src), []

    if ext in (".xml", ".musicxml", ".mxl"):
        if status_cb:
            status_cb("MusicXML 악보를 불러오는 중...")
        return load_musicxml_file(src), []

    with tempfile.TemporaryDirectory(prefix="score_omr_") as td:
        work_dir = Path(td)
        if ext == ".pdf":
            if status_cb:
                status_cb("PDF 악보 페이지를 고해상도 이미지로 변환 중...")
            img_paths = render_pdf_pages_to_pngs(
                src, work_dir / "pages", page_indices=page_indices, dpi=240
            )
        elif ext in IMAGE_EXTENSIONS:
            img_paths = [src]
        else:
            raise ValueError(f"지원하지 않는 파일 형식입니다: {ext}")

        if not img_paths:
            raise ValueError("인식할 악보 페이지가 없습니다.")

        preview_pngs = [p.read_bytes() for p in img_paths]
        page_scores: list[ScoreData] = []
        total = len(img_paths)

        for i, img_p in enumerate(img_paths, start=1):
            if status_cb:
                status_cb(
                    f"AI 악보 인식 중 ({i}/{total}페이지)... (최초 1회는 OMR 모델 다운로드로 1~2분 소요)"
                )
            xml_path = run_oemer_on_image(img_p, work_dir / f"out_{i}")
            page_scores.append(load_musicxml_file(xml_path))
            if progress_cb:
                progress_cb(i, total)

        merged = merge_scores_sequentially(page_scores, title=src.stem)
        merged.source_path = src
        return merged, preview_pngs
