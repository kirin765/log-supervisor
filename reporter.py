"""
리포트 생성 모듈

분석 결과를 텔레그램 메시지 포맷으로 변환한다.
"""

from datetime import datetime

# -----------------------------------------------------------------------------
# 상태별 이모지 매핑
# ✅ SUCCESS
# ❌ ERROR / FAILED
# ⚠️ WARNING
# ℹ️ INFO
# 🔇 NO_ACTIVITY
# -----------------------------------------------------------------------------

STATUS_EMOJI = {
    "SUCCESS": "✅",
    "ERROR": "❌",
    "FAILED": "❌",
    "WARNING": "⚠️",
    "INFO": "ℹ️",
    "NO_ACTIVITY": "🔇",
}


def build_report(results: list[dict], config: dict) -> str:
    """
    분석 결과를 텔레그램 메시지 문자열로 생성한다.

    구현사항:
    1. 헤더 생성:
       "[로그 모니터링 결과] {현재시각 YYYY-MM-DD HH:MM}"
    2. 각 프로젝트 결과를 순회하며:
       a. 알림이 필요한 결과만 포함:
          - status_changed == True (상태 변화)
          - is_duplicate == False (중복 아님)
          - 또는 상태가 ERROR/FAILED (중요 상태는 항상 포함)
       b. 프로젝트별 섹션 생성:
          - "{이모지} {프로젝트명}"
          - "- 상태: {status}"
          - "- 이전 상태: {prev_status}" (상태 변화 시만)
          - "- matched: \"{패턴}\" ({count}건)" (매칭된 패턴별)
          - "- sample: {sample_line}" (에러/실패 시 샘플 1줄, 최대 100자)
          - "- 로그 줄 수: {log_line_count}"
       c. NO_ACTIVITY인 경우:
          - "- 최근 {expected_activity_minutes}분간 로그 없음"
    3. 알림 대상이 하나도 없으면:
       - "모든 프로젝트 정상 운영 중" 메시지만 반환
    4. 텔레그램 메시지 길이 제한(4096자) 초과 시 잘라내기
       - 마지막에 "... (메시지가 잘렸습니다)" 추가
    5. 최종 문자열 반환

    Returns:
        str: 텔레그램 전송용 메시지 문자열
    """
    # 헤더 생성
    current_time = datetime.now().strftime("%Y-%m-%d %H:%M")
    lines = [f"[로그 모니터링 결과] {current_time}"]
    lines.append("")
    
    # 알림이 필요한 결과 필터링
    alert_results = []
    for result in results:
        status = result["status"]
        is_duplicate = result["is_duplicate"]
        status_changed = result["status_changed"]
        
        # 중복이 아니고 상태 변화가 있거나, 또는 ERROR/FAILED 상태라면 포함
        if not is_duplicate and (status_changed or status in ("ERROR", "FAILED")):
            alert_results.append(result)
    
    # 알림 대상이 없으면 정상 메시지 반환
    if not alert_results:
        return "모든 프로젝트 정상 운영 중"
    
    # 각 프로젝트 결과 추가
    for result in alert_results:
        project_name = result["project_name"]
        status = result["status"]
        emoji = STATUS_EMOJI.get(status, "")
        
        lines.append(f"{emoji} {project_name}")
        lines.append(f"- 상태: {status}")
        
        # 상태 변화 시 이전 상태 표시
        if result["status_changed"] and result["prev_status"]:
            lines.append(f"- 이전 상태: {result['prev_status']}")
        
        # 매칭된 패턴 표시
        for match in result["matched_patterns"]:
            pattern = match["pattern"]
            count = match["count"]
            lines.append(f"- matched: \"{pattern}\" ({count}건)")
        
        # 에러/실패 샘플 표시 (에러/실패 타입만)
        for match in result["matched_patterns"]:
            if match["type"] in ("error", "fail"):
                sample = _truncate_line(match["sample_line"], 100)
                lines.append(f"- sample: {sample}")
                break  # 첫 샘플만
        
        # NO_ACTIVITY 상태일 때 추가 정보
        if status == "NO_ACTIVITY":
            # 이건 config에서 얻어야 함
            for project in config.get("projects", []):
                if project.get("name") == project_name:
                    expected_min = project.get("expected_activity_minutes")
                    if expected_min:
                        lines.append(f"- 최근 {expected_min}분간 로그 없음")
                    break
        
        lines.append(f"- 로그 줄 수: {result['log_line_count']}")
        lines.append("")
    
    # 메시지 조합
    message = "\n".join(lines).rstrip()
    
    # 길이 제한 체크
    MAX_LENGTH = 4096
    if len(message) > MAX_LENGTH:
        message = message[:MAX_LENGTH - 20] + "\n... (메시지가 잘렸습니다)"
    
    return message


def _truncate_line(line: str, max_length: int = 100) -> str:
    """
    긴 줄을 최대 길이로 자른다.

    구현사항:
    1. line 길이가 max_length 이하면 그대로 반환
    2. 초과하면 max_length까지 자르고 "..." 추가

    Returns:
        str: 잘린 문자열
    """
    if len(line) <= max_length:
        return line
    else:
        return line[:max_length] + "..."
