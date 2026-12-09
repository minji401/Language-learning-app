"""
audio_processor.py
음성 파일에서 침묵(공백) 구간을 찾아 밀리초(ms) 단위로 측정하는 모듈입니다.
librosa의 에너지 기반 방식으로 발화 구간을 나눈 뒤, 그 사이 공백을 계산합니다.
"""

import glob
import os
import shutil
import subprocess

import librosa

# 이 길이(ms) 이상인 침묵을 '머뭇거림(hesitation)'으로 판별합니다.
HESITATION_THRESHOLD_MS = 500
# 50ms 미만의 아주 짧은 틈은 잡음/호흡 노이즈로 보고 제외합니다.
MIN_SILENCE_MS = 50

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def find_ffmpeg():
    """
    ffmpeg 실행 파일 경로를 찾습니다.
    1) PATH에 있으면 사용
    2) 없으면 WinGet 기본 설치 경로 검색 (Windows)
    """
    found = shutil.which("ffmpeg")
    if found is not None:
        return found

    pattern = os.path.join(
        os.path.expanduser("~"),
        "AppData",
        "Local",
        "Microsoft",
        "WinGet",
        "Packages",
        "Gyan.FFmpeg*",
        "*",
        "bin",
        "ffmpeg.exe",
    )
    matches = glob.glob(pattern)
    if len(matches) > 0:
        return matches[0]

    return None


def convert_to_wav(file_path, output_dir=None, max_seconds=None):
    """
    m4a/mp3 등 librosa가 바로 못 읽는 형식이거나 max_seconds 제한이 있을 때
    ffmpeg로 16kHz 모노 wav로 변환한 뒤 그 경로를 반환합니다.
    """
    ext = os.path.splitext(file_path)[1].lower()
    if ext == ".wav" and max_seconds is None:
        return file_path

    base_name = os.path.splitext(os.path.basename(file_path))[0]
    out_folder = output_dir or os.path.join(BASE_DIR, "output")
    os.makedirs(out_folder, exist_ok=True)

    suffix = f"_first{int(max_seconds)}s.wav" if max_seconds is not None else "_converted.wav"
    wav_path = os.path.join(out_folder, base_name + suffix)

    if os.path.exists(wav_path):
        print("[정보] 이미 변환된 wav 사용:", wav_path)
        return wav_path

    ffmpeg_path = find_ffmpeg()
    if ffmpeg_path is None:
        print("[오류] ffmpeg를 찾을 수 없습니다.")
        print("[안내] 터미널을 다시 열거나: winget install --id Gyan.FFmpeg -e")
        return None

    try:
        print("[정보] ffmpeg로 wav 변환 중...", file_path)
        command = [ffmpeg_path, "-y", "-i", file_path]
        if max_seconds is not None:
            command.extend(["-t", str(max_seconds)])
        command.extend(["-ac", "1", "-ar", "16000", wav_path])
        subprocess.run(command, check=True, capture_output=True)
        print("[정보] wav 변환 완료:", wav_path)
        return wav_path
    except Exception as e:
        print("[오류] ffmpeg 변환에 실패했습니다:", e)
        print("[안내] ffmpeg가 설치되어 있는지 확인해 주세요.")
        return None


def load_audio(file_path, sr=None, output_dir=None, max_seconds=None):
    """
    음성 파일을 불러옵니다.
    파일이 없거나 손상된 경우 (None, None)을 반환합니다.
    """
    if not os.path.exists(file_path):
        print("[오류] 음성 파일을 찾을 수 없습니다:", file_path)
        return None, None

    load_path = convert_to_wav(file_path, output_dir=output_dir, max_seconds=max_seconds)
    if load_path is None:
        return None, None

    try:
        y, loaded_sr = librosa.load(load_path, sr=sr)
        if max_seconds is not None and len(y) > int(loaded_sr * max_seconds):
            y = y[: int(loaded_sr * max_seconds)]
        print("[정보] 오디오 로드 성공 / 길이:", round(len(y) / loaded_sr, 2), "초")
        return y, loaded_sr
    except Exception as e:
        print("[오류] 오디오를 불러오는 중 문제가 발생했습니다:", e)
        return None, None


def _classify_silence(duration_ms, hesitation_threshold_ms=HESITATION_THRESHOLD_MS):
    if duration_ms >= hesitation_threshold_ms:
        return "hesitation"
    return "short_pause"


def find_silence_segments(
    y,
    sr,
    top_db=30,
    hesitation_threshold_ms=HESITATION_THRESHOLD_MS,
):
    """
    발화 구간 사이의 침묵을 찾아 리스트로 반환합니다.
    각 항목: {"start_ms", "end_ms", "duration_ms", "label"}
    """
    silence_list = []

    if y is None or sr is None or len(y) == 0:
        print("[안내] 분석할 오디오 데이터가 없습니다.")
        return silence_list

    non_silent = librosa.effects.split(y, top_db=top_db)

    if len(non_silent) == 0:
        total_ms = int((len(y) / sr) * 1000)
        if total_ms >= MIN_SILENCE_MS:
            silence_list.append(
                {
                    "start_ms": 0,
                    "end_ms": total_ms,
                    "duration_ms": total_ms,
                    "label": _classify_silence(total_ms, hesitation_threshold_ms),
                }
            )
        return silence_list

    # 첫 발화 시작 전 침묵
    first_start_sample = non_silent[0][0]
    if first_start_sample > 0:
        end_ms = int((first_start_sample / sr) * 1000)
        if end_ms >= MIN_SILENCE_MS:
            silence_list.append(
                {
                    "start_ms": 0,
                    "end_ms": end_ms,
                    "duration_ms": end_ms,
                    "label": _classify_silence(end_ms, hesitation_threshold_ms),
                }
            )

    # 발화와 발화 사이의 침묵
    for i in range(len(non_silent) - 1):
        current_end = non_silent[i][1]
        next_start = non_silent[i + 1][0]

        start_ms = int((current_end / sr) * 1000)
        end_ms = int((next_start / sr) * 1000)
        duration_ms = end_ms - start_ms

        if duration_ms < MIN_SILENCE_MS:
            continue

        silence_list.append(
            {
                "start_ms": start_ms,
                "end_ms": end_ms,
                "duration_ms": duration_ms,
                "label": _classify_silence(duration_ms, hesitation_threshold_ms),
            }
        )

    # 마지막 발화 이후 침묵
    last_end_sample = non_silent[-1][1]
    total_samples = len(y)
    if last_end_sample < total_samples:
        start_ms = int((last_end_sample / sr) * 1000)
        end_ms = int((total_samples / sr) * 1000)
        duration_ms = end_ms - start_ms
        if duration_ms >= MIN_SILENCE_MS:
            silence_list.append(
                {
                    "start_ms": start_ms,
                    "end_ms": end_ms,
                    "duration_ms": duration_ms,
                    "label": _classify_silence(duration_ms, hesitation_threshold_ms),
                }
            )

    print("[정보] 감지된 침묵 구간 개수:", len(silence_list))
    return silence_list


def measure_silence(
    file_path,
    top_db=30,
    output_dir=None,
    max_seconds=None,
    hesitation_threshold_ms=HESITATION_THRESHOLD_MS,
):
    """
    음성 파일 경로를 받아 침묵 구간 리스트를 반환하는 편의 함수입니다.
    """
    y, sr = load_audio(file_path, sr=None, output_dir=output_dir, max_seconds=max_seconds)
    silence_list = find_silence_segments(
        y,
        sr,
        top_db=top_db,
        hesitation_threshold_ms=hesitation_threshold_ms,
    )
    return silence_list


def get_audio_duration_ms(file_path, output_dir=None, max_seconds=None):
    """
    음성 파일의 전체 길이(ms)를 반환합니다.
    """
    y, sr = load_audio(file_path, sr=16000, output_dir=output_dir, max_seconds=max_seconds)
    if y is None or sr is None:
        return 0
    return int((len(y) / sr) * 1000)
