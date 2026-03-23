#!/usr/bin/env python3
"""
Log Supervisor - 메인 엔트리포인트

실행 흐름:
  1. config.yaml 로드
  2. state.json 로드 (이전 실행 상태)
  3. 각 프로젝트별로 로그 수집 → 패턴 분석 → 상태 판정
  4. 상태 변화 및 중복 알림 필터링
  5. 텔레그램 메시지 생성 및 전송
  6. state.json 저장 (현재 상태)
"""

import sys
import logging
from pathlib import Path
from logging.handlers import RotatingFileHandler

from config_loader import load_config
from state_manager import load_state, save_state, cleanup_old_hashes
from log_reader import read_project_logs
from analyzer import analyze_logs
from notifier import send_report, send_emergency_alert
from reporter import build_report

# -----------------------------------------------------------------------------
# 구현사항:
# - 로깅 설정: watcher.log 파일 + stdout 동시 출력
# - config.yaml 경로는 스크립트와 같은 디렉터리 기준
# - 전체 흐름을 try/except로 감싸서 watcher 자체 오류도 텔레그램 알림
# - 종료 코드: 정상=0, 설정 오류=1, 런타임 오류=2
# -----------------------------------------------------------------------------

BASE_DIR = Path(__file__).resolve().parent
LOG_DIR = BASE_DIR / "logs"


def setup_logging():
    """
    구현사항:
    - LOG_DIR 없으면 생성
    - 파일 핸들러: logs/watcher.log, RotatingFileHandler (5MB, 3개 백업)
    - 콘솔 핸들러: stdout
    - 포맷: [%(asctime)s] %(levelname)s %(name)s - %(message)s
    """
    LOG_DIR.mkdir(exist_ok=True)
    
    logger = logging.getLogger()
    logger.setLevel(logging.DEBUG)
    
    # 포맷 정의
    formatter = logging.Formatter(
        "[%(asctime)s] %(levelname)s %(name)s - %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S"
    )
    
    # 파일 핸들러 (RotatingFileHandler)
    file_handler = RotatingFileHandler(
        LOG_DIR / "watcher.log",
        maxBytes=5 * 1024 * 1024,  # 5MB
        backupCount=3
    )
    file_handler.setLevel(logging.DEBUG)
    file_handler.setFormatter(formatter)
    logger.addHandler(file_handler)
    
    # 콘솔 핸들러
    console_handler = logging.StreamHandler(sys.stdout)
    console_handler.setLevel(logging.INFO)
    console_handler.setFormatter(formatter)
    logger.addHandler(console_handler)


def main():
    """
    구현사항:
    1. setup_logging() 호출
    2. config = load_config(BASE_DIR / "config.yaml")
    3. state = load_state(BASE_DIR / "state.json")
    4. results = [] — 프로젝트별 분석 결과 리스트
    5. for project in config["projects"]:
         a. logs = read_project_logs(project, state)
         b. result = analyze_logs(project, logs, state)
         c. results.append(result)
    6. report = build_report(results, config)
    7. send_report(config["telegram"], report)
    8. save_state(state, BASE_DIR / "state.json")
    9. 예외 발생 시 로깅 + 텔레그램 긴급 알림 시도
    """
    setup_logging()
    logger = logging.getLogger(__name__)
    
    try:
        logger.info("=" * 80)
        logger.info("Log Supervisor started")
        logger.info("=" * 80)
        
        # 설정 로드
        config = load_config(BASE_DIR / "config.yaml")
        logger.info(f"Config loaded: {len(config['projects'])} project(s)")
        
        # 상태 로드
        state = load_state(BASE_DIR / "state.json")
        logger.info("State loaded")
        
        # 각 프로젝트 분석
        results = []
        for project in config["projects"]:
            project_name = project.get("name", "unknown")
            logger.info(f"Processing project: {project_name}")
            
            logs = read_project_logs(project, state)
            result = analyze_logs(project, logs, state)
            results.append(result)
            
            logger.debug(f"Project '{project_name}': status={result['status']}, "
                        f"log_lines={result['log_line_count']}, "
                        f"matched={len(result['matched_patterns'])}")
        
        # 보고서 생성 및 전송
        report = build_report(results, config)
        send_report(config["telegram"], report)
        logger.info("Report sent to Telegram")
        
        # 상태 저장
        cleanup_old_hashes(state, config.get("dedup_window_hours", 24))
        save_state(state, BASE_DIR / "state.json")
        logger.info("State saved")
        
        logger.info("Log Supervisor completed successfully")
        logger.info("=" * 80)
        return 0
        
    except SystemExit as e:
        # 설정 로드 실패 등에서 발생하는 예외
        logger.error(f"Configuration error: {e}")
        return 1
    except Exception as e:
        logger.exception(f"Unexpected error: {e}")
        
        # 텔레그램 긴급 알림 시도
        try:
            config = load_config(BASE_DIR / "config.yaml")
            error_msg = f"{type(e).__name__}: {str(e)}"
            send_emergency_alert(config.get("telegram", {}), error_msg)
        except Exception as alert_error:
            logger.error(f"Failed to send emergency alert: {alert_error}")
        
        return 2


if __name__ == "__main__":
    sys.exit(main())
