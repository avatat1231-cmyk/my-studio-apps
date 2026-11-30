"""독립 실행형 HTML5 오디오북 인터랙티브 뷰어 생성 모듈."""

from __future__ import annotations

import json
from pathlib import Path

from apps.story_video.subtitle_generator import SubtitleCue


def generate_html_player(
    title: str,
    cues: list[SubtitleCue],
    audio_rel_path: str,
    output_html: Path,
) -> Path:
    """브라우저에서 즉시 열어볼 수 있는 고품질 오디오북 인터랙티브 HTML 플레이어를 생성합니다."""
    output_html.parent.mkdir(parents=True, exist_ok=True)

    cues_data = [
        {
            "id": c.index,
            "start": round(c.start_sec, 2),
            "end": round(c.end_sec, 2),
            "text": c.text,
        }
        for c in cues
    ]
    cues_json = json.dumps(cues_data, ensure_ascii=False)

    html_content = f"""<!DOCTYPE html>
<html lang="ko">
<head>
  <meta charset="UTF-8">
  <title>{title} - 오디오북</title>
  <meta name="viewport" content="width=device-width, initial-scale=1.0">
  <style>
    * {{
      box-sizing: border-box;
      margin: 0;
      padding: 0;
    }}
    body {{
      background: #0f1117;
      color: #e2e8f0;
      font-family: -apple-system, BlinkMacSystemFont, "Malgun Gothic", "Noto Sans KR", sans-serif;
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
    }}
    header {{
      width: 100%;
      max-width: 860px;
      padding: 24px 20px 12px;
      border-bottom: 1px solid #1e293b;
      display: flex;
      justify-content: space-between;
      align-items: center;
    }}
    .title-box h1 {{
      font-size: 1.5rem;
      font-weight: 700;
      color: #f8fafc;
      letter-spacing: -0.5px;
    }}
    .title-box p {{
      font-size: 0.85rem;
      color: #94a3b8;
      margin-top: 4px;
    }}
    .badge {{
      display: inline-block;
      padding: 4px 10px;
      background: #1e293b;
      color: #38bdf8;
      font-size: 0.8rem;
      border-radius: 9999px;
      font-weight: 600;
    }}
    main {{
      width: 100%;
      max-width: 860px;
      flex: 1;
      padding: 24px 20px 140px;
      overflow-y: auto;
    }}
    .story-container {{
      display: flex;
      flex-direction: column;
      gap: 16px;
    }}
    .cue-item {{
      padding: 16px 20px;
      border-radius: 12px;
      background: #181c27;
      border: 1px solid #232938;
      color: #94a3b8;
      font-size: 1.15rem;
      line-height: 1.85;
      transition: all 0.25s ease;
      cursor: pointer;
      letter-spacing: -0.2px;
    }}
    .cue-item:hover {{
      background: #1e2433;
      color: #cbd5e1;
    }}
    .cue-item.active {{
      background: linear-gradient(135deg, #1e293b 0%, #172554 100%);
      border-color: #38bdf8;
      color: #ffffff;
      font-weight: 600;
      box-shadow: 0 4px 20px rgba(56, 189, 248, 0.15);
      transform: scale(1.01);
    }}
    .cue-item .cue-time {{
      display: block;
      font-size: 0.75rem;
      color: #64748b;
      margin-bottom: 6px;
      font-family: monospace;
    }}
    .cue-item.active .cue-time {{
      color: #38bdf8;
    }}

    /* 하단 고정 플레이어 바 */
    footer {{
      position: fixed;
      bottom: 0;
      left: 0;
      right: 0;
      background: rgba(15, 17, 23, 0.94);
      backdrop-filter: blur(12px);
      border-top: 1px solid #1e293b;
      padding: 14px 20px 18px;
      display: flex;
      flex-direction: column;
      align-items: center;
      z-index: 100;
    }}
    .player-controls {{
      width: 100%;
      max-width: 860px;
      display: flex;
      flex-direction: column;
      gap: 10px;
    }}
    .progress-bar-container {{
      width: 100%;
      display: flex;
      align-items: center;
      gap: 12px;
    }}
    .progress-bar {{
      flex: 1;
      height: 6px;
      background: #273142;
      border-radius: 9999px;
      cursor: pointer;
      position: relative;
    }}
    .progress-filled {{
      width: 0%;
      height: 100%;
      background: #38bdf8;
      border-radius: 9999px;
      transition: width 0.1s linear;
    }}
    .time-display {{
      font-size: 0.8rem;
      color: #94a3b8;
      font-family: monospace;
      min-width: 90px;
      text-align: right;
    }}
    .btn-row {{
      display: flex;
      align-items: center;
      justify-content: space-between;
    }}
    .left-tools, .right-tools {{
      display: flex;
      align-items: center;
      gap: 8px;
    }}
    .center-btns {{
      display: flex;
      align-items: center;
      gap: 12px;
    }}
    button.btn {{
      background: #1e293b;
      border: 1px solid #334155;
      color: #f1f5f9;
      padding: 8px 14px;
      border-radius: 8px;
      font-size: 0.85rem;
      cursor: pointer;
      transition: all 0.15s ease;
    }}
    button.btn:hover {{
      background: #334155;
      color: #ffffff;
    }}
    button.play-btn {{
      background: #38bdf8;
      color: #0f172a;
      border: none;
      font-weight: 700;
      padding: 10px 22px;
      font-size: 1rem;
      border-radius: 9999px;
    }}
    button.play-btn:hover {{
      background: #7dd3fc;
    }}
    select.speed-select {{
      background: #1e293b;
      border: 1px solid #334155;
      color: #f1f5f9;
      padding: 6px 10px;
      border-radius: 8px;
      font-size: 0.85rem;
      cursor: pointer;
    }}
  </style>
</head>
<body>
  <header>
    <div class="title-box">
      <h1>{title}</h1>
      <p>원문 그대로 읽어주는 오디오북</p>
    </div>
    <span class="badge">총 {len(cues)}개 문장</span>
  </header>

  <main>
    <div class="story-container" id="storyContainer"></div>
  </main>

  <footer>
    <div class="player-controls">
      <div class="progress-bar-container">
        <div class="progress-bar" id="progressBar">
          <div class="progress-filled" id="progressFilled"></div>
        </div>
        <div class="time-display" id="timeDisplay">00:00 / 00:00</div>
      </div>
      <div class="btn-row">
        <div class="left-tools">
          <label style="font-size: 0.8rem; color: #94a3b8;">배속:</label>
          <select class="speed-select" id="speedSelect">
            <option value="0.8">0.8x</option>
            <option value="1.0" selected>1.0x</option>
            <option value="1.2">1.2x</option>
            <option value="1.5">1.5x</option>
            <option value="2.0">2.0x</option>
          </select>
        </div>
        <div class="center-btns">
          <button class="btn" id="rewindBtn">⏮ -10초</button>
          <button class="btn play-btn" id="playBtn">▶ 재생</button>
          <button class="btn" id="forwardBtn">+10초 ⏭</button>
        </div>
        <div class="right-tools">
          <button class="btn" id="autoScrollBtn">📜 자동 스크롤: ON</button>
        </div>
      </div>
    </div>
  </footer>

  <audio id="audioEl" src="{audio_rel_path}"></audio>

  <script>
    const cues = {cues_json};
    const audio = document.getElementById('audioEl');
    const playBtn = document.getElementById('playBtn');
    const rewindBtn = document.getElementById('rewindBtn');
    const forwardBtn = document.getElementById('forwardBtn');
    const progressBar = document.getElementById('progressBar');
    const progressFilled = document.getElementById('progressFilled');
    const timeDisplay = document.getElementById('timeDisplay');
    const speedSelect = document.getElementById('speedSelect');
    const autoScrollBtn = document.getElementById('autoScrollBtn');
    const container = document.getElementById('storyContainer');

    let autoScroll = true;
    let currentCueIndex = -1;

    // 문장 리스트 렌더링
    cues.forEach((cue, idx) => {{
      const div = document.createElement('div');
      div.className = 'cue-item';
      div.id = 'cue-' + idx;
      div.innerHTML = `<span class="cue-time">#${{cue.id}} [${{formatTime(cue.start)}}]</span>${{cue.text}}`;
      div.addEventListener('click', () => {{
        audio.currentTime = cue.start;
        audio.play();
      }});
      container.appendChild(div);
    }});

    function formatTime(sec) {{
      const m = Math.floor(sec / 60);
      const s = Math.floor(sec % 60);
      return String(m).padStart(2, '0') + ':' + String(s).padStart(2, '0');
    }}

    playBtn.addEventListener('click', () => {{
      if (audio.paused) {{
        audio.play();
      }} else {{
        audio.pause();
      }}
    }});

    audio.addEventListener('play', () => {{ playBtn.textContent = '⏸ 일시정지'; }});
    audio.addEventListener('pause', () => {{ playBtn.textContent = '▶ 재생'; }});

    rewindBtn.addEventListener('click', () => {{ audio.currentTime = Math.max(0, audio.currentTime - 10); }});
    forwardBtn.addEventListener('click', () => {{ audio.currentTime = Math.min(audio.duration || 0, audio.currentTime + 10); }});

    speedSelect.addEventListener('change', (e) => {{
      audio.playbackRate = parseFloat(e.target.value);
    }});

    autoScrollBtn.addEventListener('click', () => {{
      autoScroll = !autoScroll;
      autoScrollBtn.textContent = '📜 자동 스크롤: ' + (autoScroll ? 'ON' : 'OFF');
    }});

    progressBar.addEventListener('click', (e) => {{
      const rect = progressBar.getBoundingClientRect();
      const pos = (e.clientX - rect.left) / rect.width;
      if (audio.duration) {{
        audio.currentTime = pos * audio.duration;
      }}
    }});

    audio.addEventListener('timeupdate', () => {{
      const cur = audio.currentTime;
      const dur = audio.duration || 0;
      if (dur > 0) {{
        progressFilled.style.width = ((cur / dur) * 100) + '%';
        timeDisplay.textContent = formatTime(cur) + ' / ' + formatTime(dur);
      }}

      // 활성 문장 찾기
      let activeIdx = -1;
      for (let i = 0; i < cues.length; i++) {{
        if (cur >= cues[i].start && cur < cues[i].end) {{
          activeIdx = i;
          break;
        }}
      }}
      if (activeIdx === -1 && cur >= cues[cues.length - 1].end) {{
        activeIdx = cues.length - 1;
      }}

      if (activeIdx !== currentCueIndex) {{
        if (currentCueIndex >= 0) {{
          const prev = document.getElementById('cue-' + currentCueIndex);
          if (prev) prev.classList.remove('active');
        }}
        currentCueIndex = activeIdx;
        if (currentCueIndex >= 0) {{
          const now = document.getElementById('cue-' + currentCueIndex);
          if (now) {{
            now.classList.add('active');
            if (autoScroll) {{
              now.scrollIntoView({{ behavior: 'smooth', block: 'center' }});
            }}
          }}
        }}
      }}
    }});
  </script>
</body>
</html>
"""
    output_html.write_text(html_content, encoding="utf-8")
    return output_html
