"""
텔레그램 알림 모듈

텔레그램 Bot API를 통해 메시지를 전송한다.
"""

import logging
import requests
import time

# -----------------------------------------------------------------------------
# 구현사항:
# -----------------------------------------------------------------------------

logger = logging.getLogger(__name__)

TELEGRAM_API_URL = "https://api.telegram.org/bot{token}/sendMessage"
MAX_MESSAGE_LENGTH = 4096


def send_report(telegram_config: dict, message: str) -> bool:
    """
    텔레그램으로 리포트 메시지를 전송한다.

    구현사항:
    1. telegram_config에서 bot_token, chat_id 추출
    2. 메시지가 비어있으면 전송하지 않고 True 반환
    3. 메시지가 MAX_MESSAGE_LENGTH 초과 시 분할 전송:
       - 줄 단위로 분할하여 4096자 이내 청크 생성
       - 각 청크를 순차 전송
    4. requests.post로 텔레그램 API 호출:
       - URL: TELEGRAM_API_URL.format(token=bot_token)
       - json: {"chat_id": chat_id, "text": message, "parse_mode": "Markdown"}
       - timeout: 10초
    5. 응답 확인: resp.raise_for_status()
    6. 실패 시 1회 재시도 (2초 대기 후)
    7. 최종 실패 시 로깅 후 False 반환 (프로그램은 중단하지 않음)

    Returns:
        bool: 전송 성공 여부
    """
    bot_token = telegram_config.get("bot_token")
    chat_id = telegram_config.get("chat_id")
    
    if not bot_token or not chat_id:
        logger.error("Missing telegram bot_token or chat_id")
        return False
    
    if not message:
        logger.debug("Empty message, skipping send")
        return True
    
    # 메시지 분할
    chunks = []
    if len(message) <= MAX_MESSAGE_LENGTH:
        chunks = [message]
    else:
        # 줄 단위로 분할
        lines = message.split("\n")
        current_chunk = ""
        
        for line in lines:
            if len(current_chunk) + len(line) + 1 <= MAX_MESSAGE_LENGTH:
                if current_chunk:
                    current_chunk += "\n"
                current_chunk += line
            else:
                if current_chunk:
                    chunks.append(current_chunk)
                current_chunk = line
        
        if current_chunk:
            chunks.append(current_chunk)
    
    # 각 청크 전송
    url = TELEGRAM_API_URL.format(token=bot_token)
    success_count = 0
    
    for i, chunk in enumerate(chunks):
        data = {
            "chat_id": chat_id,
            "text": chunk,
            "parse_mode": "Markdown"
        }
        
        # 재시도 로직
        for attempt in range(2):
            try:
                resp = requests.post(url, json=data, timeout=10)
                resp.raise_for_status()
                logger.info(f"Telegram message sent (chunk {i+1}/{len(chunks)})")
                success_count += 1
                break
            except requests.exceptions.RequestException as e:
                if attempt == 0:
                    logger.warning(f"Telegram send failed, retrying: {e}")
                    time.sleep(2)
                else:
                    logger.error(f"Telegram send failed after retry: {e}")
        else:
            # 2회 재시도 모두 실패
            continue
    
    return success_count == len(chunks)


def send_emergency_alert(telegram_config: dict, error_message: str) -> None:
    """
    watcher 자체 오류 시 긴급 알림을 전송한다.

    구현사항:
    1. 메시지 포맷: "🚨 [Log Supervisor 오류]\n{error_message}"
    2. send_report 호출
    3. 실패해도 무시 (이미 비상 상황)
    """
    message = f"🚨 [Log Supervisor 오류]\n{error_message}"
    try:
        send_report(telegram_config, message)
    except Exception as e:
        logger.error(f"Failed to send emergency alert: {e}")
