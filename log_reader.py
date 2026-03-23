"""
로그 수집 모듈

프로젝트 설정의 source 타입에 따라 적절한 방식으로 로그를 읽는다.
- file: 파일 offset 기반 증분 읽기
- journalctl: systemd 서비스 로그 조회
- docker: Docker 컨테이너 로그 조회
"""

import os
import subprocess
import logging
from pathlib import Path
from datetime import timedelta

# -----------------------------------------------------------------------------
# 구현사항:
# -----------------------------------------------------------------------------

logger = logging.getLogger(__name__)


def read_project_logs(project: dict, state: dict) -> list[str]:
    """
    프로젝트 설정에 따라 로그를 읽어 줄 단위 리스트로 반환한다.

    구현사항:
    1. project["source"]에 따라 분기:
       - "file"       → _read_file_logs()
       - "journalctl" → _read_journalctl_logs()
       - "docker"     → _read_docker_logs()
    2. 지원하지 않는 source면 로깅 후 빈 리스트 반환
    3. 읽기 실패 시 로깅 후 빈 리스트 반환 (다른 프로젝트에 영향 주지 않음)
    """
    project_name = project.get("name", "unknown")
    source = project.get("source")
    
    try:
        if source == "file":
            return _read_file_logs(project, state)
        elif source == "journalctl":
            return _read_journalctl_logs(project, state)
        elif source == "docker":
            return _read_docker_logs(project, state)
        else:
            logger.warning(f"Project '{project_name}': unsupported source '{source}'")
            return []
    except Exception as e:
        logger.error(f"Project '{project_name}': failed to read logs: {e}")
        return []


def _read_file_logs(project: dict, state: dict) -> list[str]:
    """
    파일 로그를 offset 기반으로 증분 읽기한다.

    구현사항:
    1. project["path"]에서 파일 경로 가져오기
    2. 파일 존재 여부 확인, 없으면 로깅 후 빈 리스트 반환
    3. os.stat()으로 현재 inode 확인
    4. state에서 이전 inode, offset 가져오기
    5. logrotate 감지:
       - 현재 inode ≠ 이전 inode → offset을 0으로 리셋
       - 현재 파일 크기 < 이전 offset → offset을 0으로 리셋 (파일 truncate)
    6. 파일을 offset 위치부터 읽기 (encoding='utf-8', errors='replace')
    7. 줄 단위로 분리하여 리스트 생성
    8. state 업데이트: 새 inode, 새 offset (현재 파일 위치)
    9. 읽은 줄 수 로깅

    Returns:
        list[str]: 새로 읽은 로그 줄 리스트
    """
    from state_manager import get_project_state, update_project_state
    
    project_name = project.get("name", "unknown")
    file_path = Path(project["path"])
    
    if not file_path.exists():
        logger.warning(f"Project '{project_name}': log file not found: {file_path}")
        return []
    
    try:
        stat = os.stat(file_path)
        current_inode = stat.st_ino
        current_size = stat.st_size
    except Exception as e:
        logger.error(f"Project '{project_name}': failed to stat {file_path}: {e}")
        return []
    
    project_state = get_project_state(state, project_name)
    prev_inode = project_state.get("inode")
    prev_offset = project_state.get("offset", 0)
    
    # logrotate 감지
    offset = prev_offset
    if prev_inode is not None and prev_inode != current_inode:
        logger.info(f"Project '{project_name}': inode changed (rotation detected), resetting offset")
        offset = 0
    elif current_size < prev_offset:
        logger.info(f"Project '{project_name}': file size decreased (truncate detected), resetting offset")
        offset = 0
    
    # 파일 읽기
    try:
        with open(file_path, 'r', encoding='utf-8', errors='replace') as f:
            f.seek(offset)
            content = f.read()
            new_offset = f.tell()
    except Exception as e:
        logger.error(f"Project '{project_name}': failed to read {file_path}: {e}")
        return []
    
    # 줄 단위 분리
    lines = content.splitlines()
    
    # state 업데이트
    update_project_state(state, project_name, inode=current_inode, offset=new_offset)
    
    logger.debug(f"Project '{project_name}': read {len(lines)} lines from {file_path}")
    return lines


def _read_journalctl_logs(project: dict, state: dict) -> list[str]:
    """
    systemd journalctl로 서비스 로그를 조회한다.

    구현사항:
    1. project["unit"]에서 서비스 유닛명 가져오기
    2. scan_interval_hours를 기반으로 --since 파라미터 계산
       (기본: "3 hours ago")
    3. subprocess.run으로 journalctl 실행:
       - 명령: journalctl -u {unit} --since "{since}" --no-pager -o cat
       - capture_output=True, text=True, timeout=30
    4. returncode 확인, 실패 시 로깅 후 빈 리스트 반환
    5. stdout을 줄 단위로 분리하여 반환
    6. state 업데이트: last_checked_at만 갱신 (offset 불필요)

    Returns:
        list[str]: journalctl 출력 줄 리스트
    """
    from state_manager import update_project_state
    
    project_name = project.get("name", "unknown")
    unit = project["unit"]
    scan_interval = project.get("scan_interval_hours", 3)
    since = f"{scan_interval} hours ago"
    
    try:
        result = subprocess.run(
            ["journalctl", "-u", unit, "--since", since, "--no-pager", "-o", "cat"],
            capture_output=True,
            text=True,
            timeout=30
        )
        
        if result.returncode != 0:
            logger.error(f"Project '{project_name}': journalctl failed: {result.stderr}")
            return []
        
        lines = result.stdout.splitlines()
        update_project_state(state, project_name)
        
        logger.debug(f"Project '{project_name}': read {len(lines)} lines from journalctl unit '{unit}'")
        return lines
    except subprocess.TimeoutExpired:
        logger.error(f"Project '{project_name}': journalctl timeout")
        return []
    except Exception as e:
        logger.error(f"Project '{project_name}': failed to run journalctl: {e}")
        return []


def _read_docker_logs(project: dict, state: dict) -> list[str]:
    """
    Docker 컨테이너 로그를 조회한다.

    구현사항:
    1. project["container"]에서 컨테이너명 가져오기
    2. scan_interval_hours를 기반으로 --since 파라미터 계산
       (예: "3h")
    3. subprocess.run으로 docker logs 실행:
       - 명령: docker logs {container} --since {since}
       - capture_output=True, text=True, timeout=30
       - stderr도 포함 (Docker는 stderr로 로그를 보낼 수 있음)
    4. returncode 확인, 실패 시 로깅 후 빈 리스트 반환
    5. stdout + stderr 합쳐서 줄 단위로 분리하여 반환

    Returns:
        list[str]: Docker 로그 줄 리스트
    """
    from state_manager import update_project_state
    
    project_name = project.get("name", "unknown")
    container = project["container"]
    scan_interval = project.get("scan_interval_hours", 3)
    since = f"{scan_interval}h"
    
    try:
        result = subprocess.run(
            ["docker", "logs", container, "--since", since],
            capture_output=True,
            text=True,
            timeout=30
        )
        
        if result.returncode != 0:
            logger.error(f"Project '{project_name}': docker logs failed: {result.stderr}")
            return []
        
        output = result.stdout + result.stderr
        lines = output.splitlines()
        update_project_state(state, project_name)
        
        logger.debug(f"Project '{project_name}': read {len(lines)} lines from docker container '{container}'")
        return lines
    except subprocess.TimeoutExpired:
        logger.error(f"Project '{project_name}': docker logs timeout")
        return []
    except Exception as e:
        logger.error(f"Project '{project_name}': failed to run docker logs: {e}")
        return []
