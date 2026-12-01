"""소설/원고 문서 리더 (.txt, .md, .hwp, .hwpx, .docx 지원)."""

from __future__ import annotations

import re
import struct
import xml.etree.ElementTree as ET
import zipfile
import zlib
from pathlib import Path

TEXT_DOC_EXTENSIONS: set[str] = {".txt", ".md", ".markdown", ".hwp", ".hwpx", ".docx", ".pdf"}

# HWP 5.0 확장/인라인 제어 문자(8 UTF-16 코드유닛 = 16바이트 차지)
_HWP_EXTENDED_CTRL = {1, 2, 3, 4, 5, 6, 7, 8, 9, 11, 12, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23}


def _read_plain_text(path: Path) -> str:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "cp949", "euc-kr"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace")


_META_MARKERS = (
    "작품명:",
    "부제:",
    "회차:",
    "장르:",
    "시점:",
    "핵심 키워드:",
    "중심 내용",
    "글자수",
    "수정 내용",
    "로그라인",
)


def strip_novel_metadata_header(text: str) -> str:
    """소설 원고 상단의 기획 메모·수정 이력 헤더(--- 위)를 자동으로 제거하고 본문만 반환합니다."""
    cleaned = text.strip()
    if not cleaned:
        return ""

    # '---' 구분선이 앞부분(전체 길이의 45% 이내)에 있고, 그 위 블록에 메타데이터 키워드가 2개 이상이면 제거
    sep_match = re.search(r"(?m)^\s*-{3,}\s*$", cleaned)
    if sep_match and sep_match.start() < max(2500, int(len(cleaned) * 0.45)):
        head = cleaned[: sep_match.start()]
        hits = sum(1 for m in _META_MARKERS if m in head)
        if hits >= 2:
            body = cleaned[sep_match.end() :].strip()
            if body:
                return body

    # 구분선 없이 첫 몇 줄이 메타데이터 키:값 형태인 경우도 제거
    lines = cleaned.splitlines()
    start_idx = 0
    for idx, line in enumerate(lines[:20]):
        st = line.strip()
        if not st:
            continue
        if any(st.startswith(m) for m in _META_MARKERS) or st.startswith("# [Arc"):
            start_idx = idx + 1
        elif start_idx > 0 and re.match(r"^\d+\.\s+(설정|복선|개연성|플랫폼)", st):
            start_idx = idx + 1
        else:
            break
    result = "\n".join(lines[start_idx:]).strip()
    return result or cleaned


def _clean_markdown(text: str) -> str:
    """마크다운 원고에서 서식 기호(#, **, >, ```)만 깔끔히 정리해 자연스러운 소설 본문으로 만듭니다."""
    text = strip_novel_metadata_header(text)
    lines: list[str] = []
    in_code_block = False
    for raw_line in text.splitlines():
        stripped = raw_line.strip()
        if stripped.startswith("```"):
            in_code_block = not in_code_block
            continue
        if in_code_block:
            continue
        # 제목(#), 인용(>), 구분선(---) 정리
        if re.fullmatch(r"[-*_]{3,}", stripped):
            continue
        line = re.sub(r"^#{1,6}\s+", "", raw_line)
        line = re.sub(r"^>\s?", "", line)
        # 이미지/링크 마크다운 정리: [텍스트](url) -> 텍스트
        line = re.sub(r"!\[([^\]]*)\]\([^)]+\)", r"\1", line)
        line = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", line)
        # 굵게/기울임/인라인코드 기호 제거
        line = re.sub(r"[*_`]{1,3}([^*_`]+)[*_`]{1,3}", r"\1", line)
        lines.append(line.rstrip())
    return "\n".join(lines).strip()


def _read_hwpx(path: Path) -> str:
    """한글 신형 .hwpx(ZIP+XML) 파일에서 문단별 본문 텍스트를 추출합니다."""
    paragraphs: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        section_names = sorted(
            n for n in zf.namelist() if re.match(r"^Contents/section\d+\.xml$", n, re.IGNORECASE)
        )
        if not section_names:
            section_names = sorted(n for n in zf.namelist() if n.lower().endswith(".xml") and "section" in n.lower())

        for name in section_names:
            xml_bytes = zf.read(name)
            root = ET.fromstring(xml_bytes)
            for elem in root.iter():
                tag_local = elem.tag.split("}")[-1]
                if tag_local == "p":
                    parts: list[str] = []
                    for sub in elem.iter():
                        sub_local = sub.tag.split("}")[-1]
                        if sub_local == "t" and sub.text:
                            parts.append(sub.text)
                    line = "".join(parts).strip()
                    if line:
                        paragraphs.append(line)
    return "\n".join(paragraphs).strip()


def _decode_hwp_para_text(data: bytes) -> str:
    """HWP 5.0 HWPTAG_PARA_TEXT(tag=67) 바이너리에서 UTF-16LE 본문 텍스트를 디코딩합니다."""
    n_units = len(data) // 2
    if n_units <= 0:
        return ""
    units = struct.unpack(f"<{n_units}H", data[: n_units * 2])
    out: list[str] = []
    i = 0
    while i < n_units:
        ch = units[i]
        if ch in _HWP_EXTENDED_CTRL:
            if ch == 9:
                out.append("\t")
            i += 8
        elif ch in (10, 13):
            out.append("\n")
            i += 1
        elif ch == 0:
            i += 1
        elif ch == 24:
            out.append("-")
            i += 1
        elif ch in (30, 31):
            out.append(" ")
            i += 1
        elif ch >= 32:
            out.append(chr(ch))
            i += 1
        else:
            i += 1
    return "".join(out).strip()


def _read_hwp(path: Path) -> str:
    """한글 구형 .hwp(OLE2) 파일에서 본문 텍스트를 추출합니다."""
    import olefile

    if not olefile.isOleFile(str(path)):
        # 확장자는 .hwp지만 실제로는 .hwpx(ZIP)인 경우 자동 처리
        if zipfile.is_zipfile(path):
            return _read_hwpx(path)
        raise ValueError(f"올바른 HWP 파일 형식이 아닙니다: {path.name}")

    with olefile.OleFileIO(str(path)) as ole:
        # 1) FileHeader 압축 플래그 확인
        compressed = False
        if ole.exists("FileHeader"):
            header_data = ole.openstream("FileHeader").read()
            if len(header_data) >= 40:
                flags = struct.unpack("<I", header_data[36:40])[0]
                compressed = bool(flags & 1)

        # 2) BodyText/Section0, Section1... 본문 파싱
        sections = sorted(
            ["/".join(entry) for entry in ole.listdir() if len(entry) == 2 and entry[0] == "BodyText" and entry[1].startswith("Section")],
            key=lambda s: int(re.sub(r"\D+", "", s.split("/")[-1]) or "0"),
        )
        paragraphs: list[str] = []
        for sec in sections:
            raw_sec = ole.openstream(sec).read()
            if compressed:
                try:
                    raw_sec = zlib.decompress(raw_sec, -15)
                except zlib.error:
                    try:
                        raw_sec = zlib.decompress(raw_sec)
                    except zlib.error:
                        continue
            pos = 0
            length = len(raw_sec)
            while pos + 4 <= length:
                rec_hdr = struct.unpack("<I", raw_sec[pos : pos + 4])[0]
                pos += 4
                tag_id = rec_hdr & 0x3FF
                rec_size = (rec_hdr >> 20) & 0xFFF
                if rec_size == 0xFFF:
                    if pos + 4 > length:
                        break
                    rec_size = struct.unpack("<I", raw_sec[pos : pos + 4])[0]
                    pos += 4
                if pos + rec_size > length:
                    break
                rec_data = raw_sec[pos : pos + rec_size]
                pos += rec_size
                if tag_id == 67:  # HWPTAG_PARA_TEXT
                    txt = _decode_hwp_para_text(rec_data)
                    if txt:
                        paragraphs.append(txt)

        if paragraphs:
            return "\n".join(paragraphs).strip()

        # 3) 본문 스트림 추출 실패 시 PrvText(미리보기 텍스트) 폴백
        if ole.exists("PrvText"):
            prv = ole.openstream("PrvText").read().decode("utf-16le", errors="replace")
            return prv.replace("\r\n", "\n").strip()

    raise ValueError(f"HWP 파일에서 텍스트를 추출하지 못했습니다 (암호화 또는 배포용 문서 여부 확인): {path.name}")


def _read_docx(path: Path) -> str:
    """Word .docx 파일에서 문단별 본문 텍스트를 추출합니다."""
    paragraphs: list[str] = []
    with zipfile.ZipFile(path, "r") as zf:
        if "word/document.xml" not in zf.namelist():
            return ""
        root = ET.fromstring(zf.read("word/document.xml"))
        for elem in root.iter():
            if elem.tag.split("}")[-1] == "p":
                parts = [sub.text for sub in elem.iter() if sub.tag.split("}")[-1] == "t" and sub.text]
                line = "".join(parts).strip()
                if line:
                    paragraphs.append(line)
    return "\n".join(paragraphs).strip()


def _read_pdf(path: Path) -> str:
    """PDF 파일에서 페이지별 본문 텍스트를 추출합니다 (PyMuPDF 사용)."""
    import pymupdf

    pages_text: list[str] = []
    with pymupdf.open(str(path)) as doc:
        for page in doc:
            txt = (page.get_text("text") or "").strip()
            if txt:
                pages_text.append(txt)
    joined = "\n\n".join(pages_text).strip()
    if not joined:
        raise ValueError(
            f"PDF에서 추출할 텍스트가 없습니다 (스캔된 이미지 PDF일 수 있습니다): {path.name}\n"
            "스캔 PDF는 PDF Studio에서 텍스트/OCR 변환 후 불러와 주세요."
        )
    return joined


def load_story_document(path: Path | str) -> str:
    """지원하는 소설/원고 문서(.txt, .md, .hwp, .hwpx, .docx, .pdf)에서 본문 텍스트를 읽어 반환합니다."""
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"파일을 찾을 수 없습니다: {p}")
    ext = p.suffix.lower()
    if ext == ".txt":
        return _read_plain_text(p).strip()
    if ext in (".md", ".markdown"):
        return _clean_markdown(_read_plain_text(p))
    if ext == ".hwpx":
        return _read_hwpx(p)
    if ext == ".hwp":
        return _read_hwp(p)
    if ext == ".docx":
        return _read_docx(p)
    if ext == ".pdf":
        return _read_pdf(p)
    return _read_plain_text(p).strip()
