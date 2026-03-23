"""
설정 파일 로더

config.yaml을 읽어 Python dict로 반환한다.
설정값 검증 및 기본값 적용도 여기서 처리한다.
"""

import sys
import yaml
import logging
from pathlib import Path

# -----------------------------------------------------------------------------
# 구현사항:
# -----------------------------------------------------------------------------

logger = logging.getLogger(__name__)


def load_config(config_path: Path) -> dict:
    """
    config.yaml을 로드하고 검증한다.

    구현사항:
    1. PyYAML로 config_path 읽기 (UTF-8)
    2. 필수 키 검증:
       - telegram.bot_token
       - telegram.chat_id
       - projects (최소 1개)
    3. 각 project 항목 검증:
       - name: 필수, 문자열
       - source: 필수, "file" | "journalctl" | "docker" 중 하나
       - source=file → path 필수
       - source=journalctl → unit 필수
       - source=docker → container 필수
       - *_patterns: 리스트, 비어있어도 됨
    4. 기본값 적용:
       - scan_interval_hours: 기본 3
       - dedup_window_hours: 기본 24
       - expected_activity_minutes: 기본 None (검사 안 함)
       - no_log_status: 기본 "warning"
       - success_patterns: 기본 []
       - error_patterns: 기본 []
       - fail_patterns: 기본 []
       - warn_patterns: 기본 []
    5. 검증 실패 시 명확한 에러 메시지와 함께 SystemExit 발생

    Returns:
        dict: 검증 완료된 설정 딕셔너리
    """
    try:
        with open(config_path, 'r', encoding='utf-8') as f:
            config = yaml.safe_load(f)
    except FileNotFoundError:
        logger.error(f"Config file not found: {config_path}")
        sys.exit(1)
    except yaml.YAMLError as e:
        logger.error(f"Failed to parse config file {config_path}: {e}")
        sys.exit(1)
    except Exception as e:
        logger.error(f"Error loading config: {e}")
        sys.exit(1)
    
    # 필수 키 검증
    if not config:
        logger.error("Config file is empty")
        sys.exit(1)
    
    # telegram 설정 검증
    if "telegram" not in config:
        logger.error("Missing required 'telegram' section in config")
        sys.exit(1)
    
    telegram = config["telegram"]
    if "bot_token" not in telegram or not telegram["bot_token"]:
        logger.error("Missing 'telegram.bot_token' in config")
        sys.exit(1)
    
    if "chat_id" not in telegram or not telegram["chat_id"]:
        logger.error("Missing 'telegram.chat_id' in config")
        sys.exit(1)
    
    # projects 검증
    if "projects" not in config or not config["projects"]:
        logger.error("Missing or empty 'projects' section in config")
        sys.exit(1)
    
    if not isinstance(config["projects"], list):
        logger.error("'projects' must be a list")
        sys.exit(1)
    
    # 각 프로젝트 검증
    for i, project in enumerate(config["projects"]):
        if not isinstance(project, dict):
            logger.error(f"Project {i} must be a dict")
            sys.exit(1)
        
        # name 검증
        if "name" not in project or not isinstance(project["name"], str):
            logger.error(f"Project {i}: 'name' is required and must be a string")
            sys.exit(1)
        
        # source 검증
        if "source" not in project:
            logger.error(f"Project '{project['name']}': 'source' is required")
            sys.exit(1)
        
        source = project["source"]
        if source not in ("file", "journalctl", "docker"):
            logger.error(f"Project '{project['name']}': 'source' must be 'file', 'journalctl', or 'docker'")
            sys.exit(1)
        
        # source별 필수 필드 검증
        if source == "file" and ("path" not in project or not project["path"]):
            logger.error(f"Project '{project['name']}': 'path' is required for source='file'")
            sys.exit(1)
        
        if source == "journalctl" and ("unit" not in project or not project["unit"]):
            logger.error(f"Project '{project['name']}': 'unit' is required for source='journalctl'")
            sys.exit(1)
        
        if source == "docker" and ("container" not in project or not project["container"]):
            logger.error(f"Project '{project['name']}': 'container' is required for source='docker'")
            sys.exit(1)
        
        # 패턴 리스트 검증 및 기본값 설정
        for pattern_key in ["success_patterns", "error_patterns", "fail_patterns", "warn_patterns"]:
            if pattern_key not in project:
                project[pattern_key] = []
            elif not isinstance(project[pattern_key], list):
                logger.error(f"Project '{project['name']}': '{pattern_key}' must be a list")
                sys.exit(1)
        
        # 선택 필드 기본값 설정
        if "expected_activity_minutes" not in project:
            project["expected_activity_minutes"] = None
        
        if "no_log_status" not in project:
            project["no_log_status"] = "warning"
        
        if "scan_interval_hours" not in project:
            project["scan_interval_hours"] = config.get("scan_interval_hours", 3)
        
        if "dedup_window_hours" not in project:
            project["dedup_window_hours"] = config.get("dedup_window_hours", 24)
    
    # 글로벌 기본값 설정
    if "scan_interval_hours" not in config:
        config["scan_interval_hours"] = 3
    
    if "dedup_window_hours" not in config:
        config["dedup_window_hours"] = 24
    
    logger.info(f"Config loaded successfully with {len(config['projects'])} project(s)")
    return config
