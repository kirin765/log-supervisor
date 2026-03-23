"""
로그 분석 모듈

수집된 로그 줄을 프로젝트 설정의 패턴과 대조하여 상태를 판정한다.
중복 알림 방지 및 상태 변화 감지 로직도 포함한다.
"""

import hashlib
import logging
from datetime import datetime, timedelta, timezone

# -----------------------------------------------------------------------------
# 상태 우선순위: ERROR > FAILED > WARNING > SUCCESS > NO_ACTIVITY > INFO
#
# 분석 결과 dict 구조:
# {
#   "project_name": str,
#   "status": str,              # ERROR, FAILED, WARNING, SUCCESS, NO_ACTIVITY, INFO
#   "prev_status": str | None,  # 이전 상태 (상태 변화 감지용)
#   "status_changed": bool,     # 상태가 변경되었는지
#   "matched_patterns": [       # 매칭된 패턴 목록
#     {"type": "error", "pattern": "ERROR", "sample_line": "2026-03-23 ERROR: ..."}
#   ],
#   "error_count": int,         # 에러 패턴 매칭 횟수
#   "log_line_count": int,      # 읽은 로그 줄 수
#   "is_duplicate": bool,       # 중복 알림 여부
#   "alert_hash": str | None,   # 알림 해시값
# }
# -----------------------------------------------------------------------------

logger = logging.getLogger(__name__)

STATUS_PRIORITY = {
    "ERROR": 0,
    "FAILED": 1,
    "WARNING": 2,
    "SUCCESS": 3,
    "NO_ACTIVITY": 4,
    "INFO": 5,
}


def analyze_logs(project: dict, logs: list[str], state: dict) -> dict:
    """
    로그를 분석하여 프로젝트 상태를 판정한다.

    구현사항:
    1. 로그가 비어있는 경우:
       a. expected_activity_minutes 설정이 있으면 → NO_ACTIVITY 상태
       b. 없으면 → INFO 상태 (로그 없음은 정상)
    2. 로그가 있는 경우, 모든 줄을 순회하며:
       a. error_patterns 매칭 → ERROR 후보, 매칭된 줄과 패턴 기록
       b. fail_patterns 매칭 → FAILED 후보
       c. warn_patterns 매칭 → WARNING 후보
       d. success_patterns 매칭 → SUCCESS 후보
    3. 우선순위에 따라 최종 상태 결정 (ERROR > FAILED > WARNING > SUCCESS)
       - 아무 패턴도 안 맞으면 INFO
    4. _check_status_change()로 상태 변화 감지
    5. _check_duplicate_alert()로 중복 알림 확인
    6. state 업데이트: last_status 갱신
    7. 결과 dict 반환
    """
    from state_manager import get_project_state, update_project_state
    
    project_name = project.get("name", "unknown")
    
    # 빈 로그 처리
    if not logs:
        expected_activity = project.get("expected_activity_minutes")
        status = "NO_ACTIVITY" if expected_activity else "INFO"
        
        prev_status, status_changed = _check_status_change(status, state, project_name)
        is_duplicate, alert_hash = _check_duplicate_alert([], state, project_name, 
                                                          project.get("dedup_window_hours", 24))
        
        update_project_state(state, project_name, last_status=status)
        
        return {
            "project_name": project_name,
            "status": status,
            "prev_status": prev_status,
            "status_changed": status_changed,
            "matched_patterns": [],
            "error_count": 0,
            "log_line_count": 0,
            "is_duplicate": is_duplicate,
            "alert_hash": alert_hash,
        }
    
    # 패턴 매칭
    error_matches = _match_patterns(logs, project.get("error_patterns", []))
    fail_matches = _match_patterns(logs, project.get("fail_patterns", []))
    warn_matches = _match_patterns(logs, project.get("warn_patterns", []))
    success_matches = _match_patterns(logs, project.get("success_patterns", []))
    
    # 매칭된 패턴 목록 생성
    matched_patterns = []
    for match in error_matches:
        matched_patterns.append({"type": "error", "pattern": match["pattern"], 
                               "sample_line": match["sample_line"], "count": match["count"]})
    for match in fail_matches:
        matched_patterns.append({"type": "fail", "pattern": match["pattern"], 
                               "sample_line": match["sample_line"], "count": match["count"]})
    for match in warn_matches:
        matched_patterns.append({"type": "warn", "pattern": match["pattern"], 
                               "sample_line": match["sample_line"], "count": match["count"]})
    for match in success_matches:
        matched_patterns.append({"type": "success", "pattern": match["pattern"], 
                               "sample_line": match["sample_line"], "count": match["count"]})
    
    # 상태 결정 (우선순위 기반)
    if error_matches:
        status = "ERROR"
    elif fail_matches:
        status = "FAILED"
    elif warn_matches:
        status = "WARNING"
    elif success_matches:
        status = "SUCCESS"
    else:
        status = "INFO"
    
    # 상태 변화 감지
    prev_status, status_changed = _check_status_change(status, state, project_name)
    
    # 중복 알림 확인
    is_duplicate, alert_hash = _check_duplicate_alert(matched_patterns, state, project_name,
                                                      project.get("dedup_window_hours", 24))
    
    # state 업데이트
    update_project_state(state, project_name, last_status=status)
    
    return {
        "project_name": project_name,
        "status": status,
        "prev_status": prev_status,
        "status_changed": status_changed,
        "matched_patterns": matched_patterns,
        "error_count": sum(m["count"] for m in error_matches),
        "log_line_count": len(logs),
        "is_duplicate": is_duplicate,
        "alert_hash": alert_hash,
    }


def _match_patterns(logs: list[str], patterns: list[str]) -> list[dict]:
    """
    로그 줄에서 패턴 매칭을 수행한다.

    구현사항:
    1. patterns의 각 패턴에 대해 logs의 각 줄을 검사
    2. 패턴이 줄에 포함되면(대소문자 구분) 매칭으로 기록
    3. 매칭 결과: {"pattern": str, "sample_line": str, "count": int}
    4. 같은 패턴의 매칭은 count로 합산, sample_line은 마지막 매칭 줄
    5. 매칭 리스트 반환

    Returns:
        list[dict]: 매칭 결과 리스트
    """
    matches = {}
    
    for pattern in patterns:
        for line in logs:
            if pattern in line:
                if pattern not in matches:
                    matches[pattern] = {"pattern": pattern, "sample_line": line, "count": 0}
                matches[pattern]["count"] += 1
                matches[pattern]["sample_line"] = line
    
    return list(matches.values())


def _check_status_change(current_status: str, state: dict, project_name: str) -> tuple:
    """
    상태 변화를 감지한다.

    구현사항:
    1. state에서 이전 상태(last_status) 가져오기
    2. 이전 상태와 현재 상태 비교
    3. 변화가 있으면 (prev_status, True) 반환
    4. 변화가 없으면 (prev_status, False) 반환
    5. 이전 상태가 None(최초 실행)이면 항상 변화로 간주

    Returns:
        tuple: (prev_status: str | None, status_changed: bool)
    """
    from state_manager import get_project_state
    
    project_state = get_project_state(state, project_name)
    prev_status = project_state.get("last_status")
    
    # 최초 실행이거나 상태가 다르면 변화로 간주
    if prev_status is None or prev_status != current_status:
        return (prev_status, True)
    else:
        return (prev_status, False)


def _check_duplicate_alert(matched_patterns: list[dict], state: dict,
                           project_name: str, dedup_window_hours: int) -> tuple:
    """
    중복 알림을 확인한다.

    구현사항:
    1. matched_patterns에서 에러/실패 관련 정보를 합쳐 해시 생성
       - hashlib.sha256으로 프로젝트명 + 상태 + 패턴 조합 해시
    2. state의 last_alert_hashes에서 동일 해시 검색
    3. dedup_window_hours 이내에 동일 해시가 있으면 중복으로 판정
    4. 중복이 아니면 해시를 state에 기록

    Returns:
        tuple: (is_duplicate: bool, alert_hash: str)
    """
    from state_manager import get_project_state, update_project_state
    
    # 에러/실패 패턴만 고려
    error_patterns = [m["pattern"] for m in matched_patterns if m["type"] in ("error", "fail")]
    
    if not error_patterns:
        return (False, None)
    
    # 해시 생성
    pattern_str = "|".join(sorted(error_patterns))
    hash_input = f"{project_name}:{pattern_str}"
    alert_hash = hashlib.sha256(hash_input.encode()).hexdigest()
    
    # 프로젝트 상태 가져오기
    project_state = get_project_state(state, project_name)
    last_alert_hashes = project_state.get("last_alert_hashes", {})
    
    # 이전 알림 해시 확인
    if alert_hash in last_alert_hashes:
        try:
            prev_timestamp_str = last_alert_hashes[alert_hash]
            prev_timestamp = datetime.fromisoformat(prev_timestamp_str.replace('Z', '+00:00'))
            cutoff_time = datetime.now(timezone.utc) - timedelta(hours=dedup_window_hours)
            
            if prev_timestamp >= cutoff_time:
                return (True, alert_hash)
        except (ValueError, AttributeError):
            pass
    
    # 중복 아니면 해시 기록
    last_alert_hashes[alert_hash] = datetime.now(timezone.utc).isoformat()
    update_project_state(state, project_name, last_alert_hashes=last_alert_hashes)
    
    return (False, alert_hash)
