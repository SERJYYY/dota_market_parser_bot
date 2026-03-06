import undetected_chromedriver as uc
from selenium.webdriver.common.by import By
from selenium.webdriver.support.ui import WebDriverWait
from selenium.webdriver.support import expected_conditions as EC
from selenium.common.exceptions import TimeoutException
from datetime import datetime, timezone, timedelta
import os
import requests  # для отправки в Telegram
from .tb_alert_bot.telegram_bot_data import TELEGRAM_BOT_TOKEN, TELEGRAM_CHAT_ID

# === Настройки Telegram ===


# Как получить CHAT_ID:
# 1. Напишите что-нибудь своему боту в Telegram.
# 2. Перейдите по ссылке: https://api.telegram.org/bot<ВАШ_ТОКЕН>/getUpdates
# 3. Найдите "chat": {"id": 123456789, ...} → это и есть CHAT_ID

# === Настройки отслеживания ===
TARGET_KEYWORD = "черный"  # ← часть описания, которое ищем
MAX_PRICE = 150000.0                 # ← максимальная цена (в рублях или валюте сайта)

# === Остальные настройки ===
BASE_URL = "https://market.dota2.net/?s=price&rs=4000;500000&search=fractal&sd=asc"
PAGE_SIZE = 56
OUTPUT_FOLDER = r"C:\pycharmProgs"
os.makedirs(OUTPUT_FOLDER, exist_ok=True)
UTC_PLUS_3 = timezone(timedelta(hours=3))

def send_telegram_message(text):
    """Отправка сообщения в Telegram"""
    if not TELEGRAM_BOT_TOKEN or not TELEGRAM_CHAT_ID:
        print("⚠️ Telegram не настроен — пропуск уведомления.")
        return
    url = f"https://api.telegram.org/bot{TELEGRAM_BOT_TOKEN}/sendMessage"
    payload = {
        "chat_id": TELEGRAM_CHAT_ID,
        "text": text,
        "parse_mode": "HTML"
    }
    try:
        response = requests.post(url, data=payload, timeout=10)
        if response.status_code == 200:
            print("✅ Уведомление отправлено в Telegram.")
        else:
            print(f"❌ Ошибка Telegram: {response.text}")
    except Exception as e:
        print(f"⚠️ Не удалось отправить в Telegram: {e}")

# === Браузер ===
options = uc.ChromeOptions()
options.add_argument("--no-sandbox")
options.add_argument("--disable-dev-shm-usage")
options.add_argument("--disable-extensions")
options.add_argument("--disable-plugins")

print("🚀 Запуск браузера...")
driver = uc.Chrome(options=options, use_subprocess=True)

def block_slow_resources(drv):
    blocked = [
        "*analytics*", "*doubleclick*", "*googletagmanager*", "*cloudflareinsights*",
        "*adservice*", "*font*", "*.css", "*.png", "*.jpg", "*.jpeg", "*.webp", "*.gif",
        "*.woff", "*.woff2", "*.ttf"
    ]
    drv.execute_cdp_cmd('Network.setBlockedURLs', {"urls": blocked})
    drv.execute_cdp_cmd('Network.enable', {})

block_slow_resources(driver)
driver.set_page_load_timeout(8)
wait = WebDriverWait(driver, 5)

all_results = []

try:
    print(f"🌐 Открываем: {BASE_URL}")
    driver.get(BASE_URL)
    print("\n⏳ Пройдите CAPTCHA, затем нажмите Enter.")
    input()

    page = 1
    while True:
        url = BASE_URL if page == 1 else f"{BASE_URL}&p={page}"
        print(f"\n{'='*60}\n📄 Страница {page}: {url}")
        driver.get(url)

        try:
            wait.until(EC.presence_of_element_located((By.CSS_SELECTOR, ".market-sales .market-items")))
        except:
            print("   ❌ Контейнер .market-sales не найден.")
            break

        item_links = driver.find_elements(By.CSS_SELECTOR, ".market-sales .market-items > a.item")
        raw_links = [el.get_attribute("href") for el in item_links if el.get_attribute("href")]

        seen = set()
        links = []
        for link in raw_links:
            if link not in seen:
                links.append(link)
                seen.add(link)

        current_count = len(links)
        print(f"   Найдено товаров: {current_count}")

        if current_count == 0:
            break

        for i, link in enumerate(links, 1):
            timestamp = datetime.now(UTC_PLUS_3).strftime("%H:%M:%S")
            print(f"   [{i}/{current_count}] Открываем: {link} ({timestamp})")

            try:
                driver.get(link)
            except TimeoutException:
                pass

            # Цена
            try:
                price_elem = wait.until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, "div.ip-bestprice"))
                )
                price_text = price_elem.text.strip().replace(" ", "").replace("₽", "").replace("$", "")
                price = float(price_text)
            except Exception as e:
                price = None
                print(f"   ⚠️ Цена не распознана: {e}")

            # Описание
            try:
                descr_elem = wait.until(
                    EC.presence_of_element_located((By.CSS_SELECTOR, "div.expansible#descr"))
                )
                description = descr_elem.text.strip()
            except Exception as e:
                description = f"Описание не загружено: {str(e)}"

            # Сохраняем
            all_results.append(f"🔗 {link}\n💰 Цена: {price if price is not None else 'неизвестно'}\n📝 {description}\n")

            # === Проверка на уведомление ===
            if (
                price is not None
                and price <= MAX_PRICE
                and TARGET_KEYWORD.lower() in description.lower()
            ):
                message = (
                    f"🔔 Найден подходящий товар!\n\n"
                    f"Описание: {description}\n\n"
                    f"Цена: {price} ₽\n"
                    f"Ссылка: {link}"
                )
                print("📢 Условие выполнено — отправка в Telegram...")
                send_telegram_message(message)

        if current_count < PAGE_SIZE:
            print(f"   ✅ Меньше {PAGE_SIZE} товаров — конец каталога.")
            break

        page += 1

    # Сохранение
    now_utc3 = datetime.now(UTC_PLUS_3)
    filename = f"tb arcanes description [{now_utc3.strftime('%Y-%m-%d %H-%M-%S')}].txt"
    filepath = os.path.join(OUTPUT_FOLDER, filename)

    with open(filepath, "w", encoding="utf-8") as f:
        f.write("\n".join(all_results))

    print(f"\n✅ Готово! Файл сохранён:\n{filepath}")

except KeyboardInterrupt:
    print("\n🛑 Прервано пользователем.")
except Exception as e:
    print(f"\n💥 Ошибка: {e}")
finally:
    print("\n🔚 Закрытие браузера...")
    driver.quit()