"""소설 장면에 맞춘 AI 이미지 생성 및 캐싱 모듈.

외부 AI API(Google Imagen/Gemini, OpenAI DALL-E) 및 무료 공개 AI(Pollinations)를 지원합니다.
"""

from __future__ import annotations

import concurrent.futures
import json
import os
import shutil
import time
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Callable


def is_valid_image_file(path: Path) -> bool:
    """정상적인 AI 생성 이미지 파일인지 검증합니다.
    
    오프라인 단색 폴백 캔버스(정확히 2,764,854 바이트의 BMP)나 손상된 파일은 유효한 캐시로 인정하지 않습니다.
    """
    if not path.is_file():
        return False
    sz = path.stat().st_size
    # 3KB 미만이거나 어두운 단색 BMP 폴백 크기(2,764,854)인 경우 무효
    if sz < 3000 or sz == 2764854:
        return False
    return True


class AiImageGenerator:
    """AI 이미지 생성기."""

    def __init__(self, api_key: str | None = None, provider: str = "auto") -> None:
        self.api_key = api_key or os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY")
        self.provider = provider  # "auto", "google", "openai", "pollinations"

    def generate_image(self, prompt: str, output_path: Path, width: int = 1280, height: int = 720) -> Path:
        """단일 장면에 대한 AI 이미지를 생성하여 지정한 경로에 저장합니다."""
        if is_valid_image_file(output_path):
            return output_path

        output_path.parent.mkdir(parents=True, exist_ok=True)

        # 1. Google Gemini / Imagen API 키가 있는 경우
        if self.api_key and (self.provider in ("auto", "google")):
            try:
                return self._generate_google_imagen(prompt, output_path, width, height)
            except Exception as exc:
                print(f"Google Imagen API 생성 실패, 대체 엔진으로 전환: {exc}")

        # 2. 무료 공개 AI 이미지 API (Pollinations.ai) - 최대 3회 재시도
        for attempt in range(1, 4):
            try:
                res = self._generate_pollinations(prompt, output_path, width, height, seed_offset=attempt * 17)
                if is_valid_image_file(res):
                    return res
            except Exception as exc:
                print(f"공개 AI 이미지 생성 시도 {attempt}/3 실패: {exc}")
                time.sleep(1.2 * attempt)

        # 3. 오프라인 그래픽 캔버스 폴백 (네트워크 미연결 시에도 무중단 보장)
        return self._generate_fallback_canvas(prompt, output_path, width, height)

    def generate_scene_images(
        self,
        scenes: list[dict],
        output_dir: Path,
        blended_style: str,
        title: str = "소설",
        on_progress: Callable[[int, int, str], None] | None = None,
    ) -> list[Path]:
        """소설의 여러 장면에 대한 AI 이미지를 3개 스레드로 병렬 생성하여 대기 시간을 대폭 단축합니다.
        
        [Never-Black Policy]
        특정 씬 생성에 실패하더라도 검은 단색 화면이 절대 나타나지 않도록,
        성공한 이미지를 지능적으로 계승하여 모든 장면에 풍성한 그림이 채워지도록 보장합니다.
        """
        from .visual_styles import generate_scene_prompt

        output_dir.mkdir(parents=True, exist_ok=True)
        total = len(scenes)
        image_paths: list[Path] = [
            output_dir / f"scene_{sc.get('index', i):03d}.png"
            for i, sc in enumerate(scenes, start=1)
        ]

        # 작업 대상 목록 선별 (이미 유효한 파일은 건너뜀)
        tasks_to_generate: list[tuple[int, dict, Path, str]] = []
        for i, (sc, img_p) in enumerate(zip(scenes, image_paths), start=1):
            if is_valid_image_file(img_p):
                continue
            prompt = generate_scene_prompt(
                text_excerpt=sc.get("text_excerpt", ""),
                blended_style=blended_style,
                api_key=self.api_key,
                title=title,
            )
            tasks_to_generate.append((i, sc, img_p, prompt))

        completed_count = total - len(tasks_to_generate)
        if on_progress:
            on_progress(completed_count, total, f"AI 삽화 준비 완료 ({completed_count}/{total})...")

        # 미생성 이미지들을 최대 3개 작업자로 병렬 다운로드 (속도 3배~4배 가속)
        if tasks_to_generate:
            def _worker(item: tuple[int, dict, Path, str]) -> tuple[int, Path, bool]:
                idx, sc_data, path, prompt_str = item
                success = False
                try:
                    self.generate_image(prompt_str, path)
                    success = is_valid_image_file(path)
                except Exception as exc:
                    print(f"장면 {idx} 병렬 생성 오류: {exc}")
                return idx, path, success

            with concurrent.futures.ThreadPoolExecutor(max_workers=3) as executor:
                futures = [executor.submit(_worker, t) for t in tasks_to_generate]
                for fut in concurrent.futures.as_completed(futures):
                    completed_count += 1
                    try:
                        idx, path, ok = fut.result()
                        excerpt = scenes[idx - 1].get("text_excerpt", "")
                        status_tag = "완료" if ok else "폴백 처리"
                        if on_progress:
                            on_progress(completed_count, total, f"장면 {idx}/{total} 삽화 {status_tag}: {excerpt[:22]}...")
                    except Exception as e:
                        print(f"작업 완료 처리 오류: {e}")

        # [Never-Black Policy]: 유효하지 않은 파일들을 전후 성공 이미지로 계승 복제
        first_valid = next((p for p in image_paths if is_valid_image_file(p)), None)
        last_valid: Path | None = None

        for p in image_paths:
            if is_valid_image_file(p):
                last_valid = p
            else:
                # 1순위: 직전 유효 이미지 복사
                if last_valid and is_valid_image_file(last_valid):
                    shutil.copyfile(last_valid, p)
                # 2순위: 전체 중 첫 번째 성공 이미지 복사
                elif first_valid and is_valid_image_file(first_valid):
                    shutil.copyfile(first_valid, p)
                # 3순위: 극단적 오프라인 시 따뜻한 한지 캔버스 생성
                else:
                    self._generate_fallback_canvas("traditional scene", p, 1280, 720)

        return image_paths

    def _generate_pollinations(
        self,
        prompt: str,
        output_path: Path,
        width: int,
        height: int,
        seed_offset: int = 0,
    ) -> Path:
        # 안전한 영문 프롬프트 전달 (한글이나 개행문자 정리)
        clean_prompt = prompt.replace("\n", " ").strip()
        encoded = urllib.parse.quote(clean_prompt[:320])
        # 시드 값을 프롬프트 해시와 오프셋으로 조합
        seed = (abs(hash(clean_prompt)) + seed_offset) % 999999
        url = f"https://image.pollinations.ai/prompt/{encoded}?width={width}&height={height}&nologo=true&seed={seed}&enhance=true"
        req = urllib.request.Request(
            url,
            headers={
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36",
                "Accept": "image/webp,image/apng,image/*,*/*;q=0.8",
            },
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            data = resp.read()
            if len(data) > 3000:
                output_path.write_bytes(data)
                return output_path
        raise RuntimeError("유효한 이미지 데이터를 수신하지 못했습니다.")

    def _generate_google_imagen(self, prompt: str, output_path: Path, width: int, height: int) -> Path:
        """Google Imagen 3 API 호출."""
        url = (
            f"https://generativelanguage.googleapis.com/v1beta/models/imagen-3.0-generate-002:predict"
            f"?key={self.api_key}"
        )
        payload = json.dumps(
            {
                "instances": [{"prompt": prompt}],
                "parameters": {
                    "sampleCount": 1,
                    "aspectRatio": "16:9",
                    "outputOptions": {"mimeType": "image/jpeg"},
                },
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            url,
            data=payload,
            headers={"Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=30) as resp:
            res_json = json.loads(resp.read().decode("utf-8"))
            import base64

            b64_data = res_json["predictions"][0]["bytesBase64Encoded"]
            output_path.write_bytes(base64.b64decode(b64_data))
            return output_path

    def _generate_fallback_canvas(self, prompt: str, output_path: Path, width: int, height: int) -> Path:
        """오프라인 환경용 24비트 BMP 이미지 생성."""
        import struct

        row_stride = ((width * 3 + 3) // 4) * 4
        img_size = row_stride * height
        file_size = 54 + img_size

        # BMP 헤더 (54바이트)
        header = struct.pack(
            "<2sIHHI",
            b"BM",
            file_size,
            0,
            0,
            54,
        )
        info_header = struct.pack(
            "<IIIHHIIIIII",
            40,
            width,
            height,
            1,
            24,
            0,
            img_size,
            2835,
            2835,
            0,
            0,
        )

        # 부드럽고 따뜻한 한지(고서) 느낌의 앤틱 베이지 그라데이션 픽셀 데이터
        pixels = bytearray(img_size)
        for y in range(height):
            t = y / max(1, height)
            # 온화한 한지 크림톤 (RGB: 236~245, 230~238, 218~225)
            r = int(242 - 12 * t)
            g = int(235 - 14 * t)
            b = int(220 - 16 * t)
            row_offset = y * row_stride
            for x in range(width):
                px_offset = row_offset + x * 3
                # BMP는 BGR 순서로 저장
                pixels[px_offset] = b
                pixels[px_offset + 1] = g
                pixels[px_offset + 2] = r

        output_path.write_bytes(header + info_header + bytes(pixels))
        return output_path
