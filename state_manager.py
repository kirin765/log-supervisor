"""
상태 관리 모듈

state.json을 통해 프로젝트별 마지막 읽은 위치, 상태, 알림 해시를 관리한다.
프로그램 실행 간 연속성을 보장하는 핵심 모듈이다.
"""

import json
import logging
from pathlib import Path
from datetime import datetime, timedelta, timezone

# -----------------------------------------------------------------------------
# state.json 구조:
# {
#   "project-name": {
#     "inode": int,              # 파일 로그 전용: 마지막 읽은 파일의 inode
#     "offset": int,             # 파일 로그 전용: 마지막 읽은 위치 (바이트)
#     "last_status": str,        # 마지막 판정 상태 (SUCCESS, ERROR, FAILED, WARNING, INFO, NO_ACTIVITY)
#     "last_checked_at": str,    # 마지막 확인 시각 (ISO 8601)
#     "last_alert_hashes": {     # 중복 알림 방지용 해시 → 전송 시각
#       "hash_value": "ISO 8601 timestamp"
#     }
#   }
# }
# -----------------------------------------------------------------------------

logger = logging.getLogger(__name__)


def load_state(state_path: Path) -> dict:
    """
    state.json을 로드한다.

    구현사항:
    1. state_path가 존재하지 않으면 빈 dict 반환
    2. JSON 파싱 실패 시 로깅 후 빈 dict 반환 (손상된 상태 파일 대응)
    3. 정상이면 dict 반환
    """
    if not state_path.exists():
        return {}
    
    try:
        with open(state_path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except json.JSONDecodeError as e:
        logger.warning(f"Failed to parse {state_path}: {e}")
        return {}
    except Exception as e:
        logger.error(f"Error loading state from {state_path}: {e}")
        return {}


def save_state(state: dict, state_path: Path) -> None:
    """
    state.json에 현재 상태를 저장한다.

    구현사항:
    1. 먼저 임시 파일(state_path.with_suffix('.tmp'))에 쓰기
    2. 쓰기 완료 후 rename으로 원자적 교체 (중간 크래시 대응)
    3. JSON 직렬화 시 indent=2, ensure_ascii=False
    4. 저장 실패 시 로깅 (프로그램은 중단하지 않음)
    """
    tmp_path = state_path.with_suffix('.tmp')
    
    try:
        with open(tmp_path, 'w', encoding='utf-8') as f:
            json.dump(state, f, indent=2, ensure_ascii=False)
        tmp_path.replace(state_path)
        logger.debug(f"State saved to {state_path}")
    except Exception as e:
        logger.error(f"Failed to save state to {state_path}: {e}")


def get_project_state(state: dict, project_name: str) -> dict:
    """
    특정 프로젝트의 상태를 반환한다. 없으면 초기 상태 생성.

    구현사항:
    1. state에 project_name 키가 없으면 초기 상태 dict 생성:
       {"inode": None, "offset": 0, "last_status": None,
        "last_checked_at": None, "last_alert_hashes": {}}
    2. state[project_name]에 저장 후 반환
    """
    if project_name not in state:
        state[project_name] = {
            "inode": None,
            "offset": 0,
            "last_status": None,
            "last_checked_at": None,
            "last_alert_hashes": {}
        }
    return state[project_name]


def update_project_state(state: dict, project_name: str, **kwargs) -> None:
    """
    프로젝트 상태를 업데이트한다.

    구현사항:
    1. get_project_state로 현재 상태 가져오기
    2. kwargs로 전달된 키-값 쌍으로 업데이트
    3. last_checked_at은 항상 현재 시각(ISO 8601)으로 갱신
    """
    project_state = get_project_state(state, project_name)
    project_state.update(kwargs)
    project_state["last_checked_at"] = datetime.now(timezone.utc).isoformat()


def cleanup_old_hashes(state: dict, dedup_window_hours: int) -> None:
    """
    만료된 알림 해시를 정리한다.

    구현사항:
    1. 모든 프로젝트의 last_alert_hashes 순회
    2. dedup_window_hours보다 오래된 해시 항목 삭제
    3. 해시 정리 수는 디버그 로깅
    """
    cutoff_time = datetime.now(timezone.utc) - timedelta(hours=dedup_window_hours)
    total_cleaned = 0
    
    for project_name, project_state in state.items():
        if "last_alert_hashes" not in project_state:
            continue
        
        hashes_to_remove = []
        for hash_value, timestamp_str in project_state["last_alert_hashes"].items():
            try:
                timestamp = datetime.fromisoformat(timestamp_str.replace('Z', '+00:00'))
                if timestamp < cutoff_time:
                    hashes_to_remove.append(hash_value)
            except (ValueError, AttributeError):
                hashes_to_remove.append(hash_value)
        
        for hash_value in hashes_to_remove:
            del project_state["last_alert_hashes"][hash_value]
            total_cleaned += 1
    
    logger.debug(f"Cleaned {total_cleaned} expired alert hashes")
