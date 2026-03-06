# python TbArcaneMonitoring.py
import threading
import time
import json
import os
import requests
from datetime import datetime
from telegram_bot_data import BOT_TOKEN, INSTRUCTION_URL
from telegram import Update, ReplyKeyboardMarkup
from telegram.ext import Application, CommandHandler, MessageHandler, ContextTypes, filters

import undetected_chromedriver as uc
from selenium.webdriver.common.by import By

# === НАСТРОЙКИ ===


# Шаблон URL: минимальная цена = 10, максимальная — из настроек
URL_TEMPLATE = "https://market.dota2.net/?s=price&rs=5000;{max_price}&search=dark%20artistry%20cape&sd=asc"

SETTINGS_FILE = "user_settings.json"
PAGE_SIZE = 56

# Загрузка настроек
if os.path.exists(SETTINGS_FILE):
    with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
        user_settings = json.load(f)
else:
    user_settings = {}

user_checking = {}

# === Вспомогательные функции ===
def save_settings():
    with open(SETTINGS_FILE, "w", encoding="utf-8") as f:
        json.dump(user_settings, f, ensure_ascii=False, indent=2)

def send_telegram_message(text, chat_id):
    url = f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage"
    payload = {"chat_id": chat_id, "text": text, "parse_mode": "HTML"}
    try:
        requests.post(url, data=payload, timeout=10)
    except Exception as e:
        print(f"⚠️ Ошибка отправки в Telegram: {e}")

def block_slow_resources(driver):
    blocked = [
        "*analytics*", "*doubleclick*", "*googletagmanager*", "*cloudflareinsights*",
        "*adservice*", "*font*", "*.css", "*.png", "*.jpg", "*.jpeg", "*.webp"
    ]
    driver.execute_cdp_cmd('Network.setBlockedURLs', {"urls": blocked})
    driver.execute_cdp_cmd('Network.enable', {})

def wait_for_elements(driver, selectors, timeout=5):
    start = time.time()
    results = {sel: None for sel in selectors}
    found_count = 0
    while time.time() - start < timeout and found_count < len(selectors):
        for sel in selectors:
            if results[sel] is None:
                try:
                    el = driver.find_element(By.CSS_SELECTOR, sel)
                    results[sel] = el
                    found_count += 1
                except:
                    pass
        time.sleep(0.1)
    return results

# === Основной парсер ===
def run_parser(user_id, chat_id, target_keyword, max_price):
    global user_checking

    if user_checking.get(user_id, False):
        send_telegram_message("🔄 Ваш поиск уже запущен.", chat_id)
        return

    user_checking[user_id] = True
    base_url = URL_TEMPLATE.format(max_price=int(max_price))

    send_telegram_message(
        f"🔍 Начинаю поиск:\nОписание: <b>{target_keyword}</b>\nМакс. цена: <b>{max_price} ₽</b>",
        chat_id
    )

    driver = None
    notification_count = 0
    try:
        options = uc.ChromeOptions()
        options.add_argument("--no-sandbox")
        options.add_argument("--disable-dev-shm-usage")
        options.page_load_strategy = "none"
        driver = uc.Chrome(
            options=options,
            use_subprocess=True,
            version_main=144  # ← ваша версия Chrome
        )
        block_slow_resources(driver)

        print(f"⏳ Открываем первую страницу: {base_url}")
        driver.get(base_url)

        # Ожидание CAPTCHA
        captcha_passed = False
        for _ in range(25):
            time.sleep(1)
            try:
                driver.find_element(By.CSS_SELECTOR, ".market-sales .market-items")
                captcha_passed = True
                break
            except:
                continue

        if not captcha_passed:
            send_telegram_message("❌ CAPTCHA не пройдена за 25 сек.", chat_id)
            print("❌ CAPTCHA не пройдена.")
            return

        # === Парсинг страниц ===
        page = 1
        while True:
            if page > 1:
                url = f"{base_url}&p={page}"
                print(f"\n{'='*60}")
                print(f"[Страница {page}] Открываем: {url}")
                driver.get(url)

                # Ждём контейнер
                loaded = False
                for _ in range(10):
                    time.sleep(0.3)
                    try:
                        driver.find_element(By.CSS_SELECTOR, ".market-sales .market-items")
                        loaded = True
                        break
                    except:
                        continue
                if not loaded:
                    print(f"[Страница {page}] Не загружена — завершение.")
                    break

            # Сбор ссылок
            try:
                raw_links = driver.execute_script("""
                    const links = document.querySelectorAll('.market-sales .market-items > a.item');
                    return Array.from(links).map(el => el.href).filter(href => href);
                """)
            except:
                raw_links = []

            # Уникальные ссылки
            seen = set()
            links = []
            for link in raw_links:
                if link not in seen:
                    links.append(link)
                    seen.add(link)

            current_count = len(links)
            if current_count == 0:
                if page == 1:
                    print("⚠️ Товары не найдены на первой странице.")
                break

            # ЛОГ: открытие страницы
            print(f"\n{'='*60}")
            print(f"[Страница {page}] Открыта. Найдено {current_count} товаров.")

            # Обработка товаров
            for i, link in enumerate(links, 1):
                try:
                    driver.get(link)
                except:
                    print(f"[Товар {i}/{current_count}] Ошибка открытия — пропуск.")
                    continue

                timestamp = datetime.now().strftime("%H:%M:%S")
                print(f"[Товар {i}/{current_count}] {timestamp} — {link}")

                # Получаем цену и описание через JavaScript — мгновенно и без ошибок
                try:
                    price_text = driver.execute_script("""
                        const el = document.querySelector('div.ip-bestprice');
                        return el ? el.innerText : null;
                    """)
                    if price_text:
                        price = float(price_text.strip().replace(" ", "").replace("₽", "").replace("$", ""))
                    else:
                        price = None
                except:
                    price = None

                try:
                    description = driver.execute_script("""
                        const el = document.querySelector('div.expansible#descr');
                        return el ? el.innerText : 'Описание недоступно';
                    """)
                except:
                    description = "Описание недоступно"

                desc_short = description.split('\n')[0][:60] if description else "—"
                print(f"    → {desc_short} | Цена: {price} ₽")

                if price is not None and price <= max_price and target_keyword.lower() in description.lower():
                    message = (
                        f"🔔 <b>Найден подходящий товар!</b>\n\n"
                        f"Цена: <b>{price} ₽</b>\n"
                        f"Описание:\n{description[:300]}...\n\n"
                        f"Ссылка: {link}"
                    )
                    send_telegram_message(message, chat_id)
                    notification_count += 1
                    time.sleep(0.5)

            if current_count < PAGE_SIZE:
                print(f"[Страница {page}] Последняя страница — завершение.")
                break
            page += 1

        # Итог
        if notification_count == 0:
            send_telegram_message("✅ Поиск завершён. Подходящих товаров не найдено.", chat_id)
        else:
            send_telegram_message(f"✅ Поиск завершён! Отправлено <b>{notification_count}</b> уведомлений.", chat_id)

    except Exception as e:
        error_msg = f"💥 Ошибка при парсинге:\n<code>{str(e)}</code>"
        send_telegram_message(error_msg, chat_id)
        print(f"💥 Ошибка: {e}")
    finally:
        if driver:
            driver.quit()
        user_checking[user_id] = False

# === Telegram-интерфейс ===
def get_main_keyboard():
    return ReplyKeyboardMarkup(
        [["Цена", "Описание"], ["Запустить поиск", "Все самоцветы (PDF)"]],
        resize_keyboard=True,
        one_time_keyboard=False
    )

async def start(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    if user_id not in user_settings:
        user_settings[user_id] = {"description": "", "price": 0}
        save_settings()

    desc = user_settings[user_id]["description"] or "не задано"
    price = user_settings[user_id]["price"] or "не задана"

    await update.message.reply_text(
        f"🔧 Текущие настройки:\n"
        f"Описание: <b>{desc}</b>\n"
        f"Макс. цена: <b>{price} ₽</b>\n\n"
        f"Выберите действие:",
        reply_markup=get_main_keyboard(),
        parse_mode="HTML"
    )

async def handle_message(update: Update, context: ContextTypes.DEFAULT_TYPE):
    user_id = str(update.effective_user.id)
    text = update.message.text.strip()

    if user_id not in user_settings:
        user_settings[user_id] = {"description": "", "price": 0}

    if text == "Цена":
        await update.message.reply_text("Введите максимальную цену (в рублях):")
        context.user_data["awaiting"] = "price"

    elif text == "Описание":
        await update.message.reply_text("Введите описание (ключевое слово):")
        context.user_data["awaiting"] = "description"

    elif text == "Запустить поиск":
        desc = user_settings[user_id]["description"]
        price = user_settings[user_id]["price"]
        if not desc or not price:
            await update.message.reply_text(
                "❌ Сначала задайте описание и цену!",
                reply_markup=get_main_keyboard()
            )
        else:
            chat_id = str(update.effective_chat.id)
            thread = threading.Thread(target=run_parser, args=(user_id,chat_id, desc, price))
            thread.start()
            await update.message.reply_text("🔍 Поиск запущен! Ожидайте уведомлений...")

    elif text == "Все самоцветы (PDF)":
        await update.message.reply_text(
            f"📄 <b>Ссылка на все виды аркан:</b>\n{INSTRUCTION_URL}",
            parse_mode="HTML"
        )

    else:
        if context.user_data.get("awaiting") == "price":
            try:
                price_val = float(text)
                if price_val <= 0:
                    raise ValueError
                user_settings[user_id]["price"] = price_val
                save_settings()
                await update.message.reply_text(
                    f"✅ Цена установлена: {price_val} ₽",
                    reply_markup=get_main_keyboard()
                )
            except:
                await update.message.reply_text("❌ Неверный формат. Введите число > 0:")
                return

        elif context.user_data.get("awaiting") == "description":
            user_settings[user_id]["description"] = text
            save_settings()
            await update.message.reply_text(
                f"✅ Описание установлено: {text}",
                reply_markup=get_main_keyboard()
            )

        else:
            await update.message.reply_text(
                "Пожалуйста, используйте кнопки ниже:",
                reply_markup=get_main_keyboard()
            )

        context.user_data["awaiting"] = None

# === Запуск ===
def main():
    app = Application.builder().token(BOT_TOKEN).build()
    app.add_handler(CommandHandler("start", start))
    app.add_handler(MessageHandler(filters.TEXT & ~filters.COMMAND, handle_message))
    print("🤖 Бот запущен. Напишите /start в Telegram.")
    app.run_polling()

if __name__ == "__main__":
    main()