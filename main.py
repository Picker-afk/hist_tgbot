import logging
import random
import os
from typing import Dict, Any, Optional
from pymongo import MongoClient
from telegram import Update, ReplyKeyboardMarkup, ReplyKeyboardRemove
from telegram.ext import Application, CommandHandler, MessageHandler, filters, ContextTypes, ConversationHandler
from dotenv import load_dotenv

load_dotenv()

logging.basicConfig(
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s',
    level=logging.INFO
)
logger = logging.getLogger(__name__)

MAIN_MENU, PEOPLE_BROWSE, QUIZ_QUESTION, QUIZ_RESULT = range(4)

users_data: Dict[int, Dict[str, Any]] = {}

MONGODB_URI = os.getenv('MONGODB_URI', 'mongodb://localhost:27017/history_bot')
BOT_TOKEN = os.getenv('BOT_TOKEN')

if not BOT_TOKEN:
    logger.error("BOT_TOKEN не установлен! Создайте .env с BOT_TOKEN=ваш_токен")
    exit(1)


def get_mongo_client():
    """Подключение к MongoDB"""
    try:
        client = MongoClient(MONGODB_URI, serverSelectionTimeoutMS=5000)
        client.admin.command('ping')
        logger.info("MongoDB подключен")
        return client
    except Exception as e:
        logger.error(f"MongoDB ошибка: {e}")
        raise


def get_database():
    """Получение базы данных history_bot"""
    client = get_mongo_client()
    return client["hist"]


def get_people_collection():
    """Коллекция биографий"""
    db = get_database()
    return db['people']


def get_quiz_collection():
    """Коллекция викторины"""
    db = get_database()
    return db['questions']


async def start(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user = update.effective_user
    welcome_text = (
        f"Привет, {user.first_name}!\n"
        "Я — бот по истории и науке.\n\n"
        "Выбери действие:"
    )

    keyboard = [["Биографии"], ["Викторина"]]

    await update.message.reply_text(
        welcome_text,
        reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
    )
    return MAIN_MENU


async def handle_main_menu(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user_id = update.effective_user.id
    choice = update.message.text

    if "Биографии" in choice:
        users_data[user_id] = {'mode': 'people', 'shown_ids': []}
        person = await get_next_person(user_id)
        if person:
            await show_person(update, person)
            return PEOPLE_BROWSE
        else:
            await update.message.reply_text("Нет данных о людях в БД")
            await show_main_menu(update)
            return MAIN_MENU

    elif "Викторина" in choice:
        users_data[user_id] = {
            'mode': 'quiz', 'score': 0, 'total_answered': 0,
            'current_question': None, 'answered_questions': []
        }
        question = await get_next_question(user_id)
        if question:
            await show_quiz_question(update, question)
            return QUIZ_QUESTION
        else:
            await update.message.reply_text("Нет вопросов в БД")
            await show_main_menu(update)
            return MAIN_MENU

    return MAIN_MENU


async def get_next_person(user_id: int) -> Optional[Dict]:
    try:
        collection = get_people_collection()
        shown_ids = users_data.get(user_id, {}).get('shown_ids', [])

        pipeline = [{'$sample': {'size': 1}}] if not shown_ids else [
            {'$match': {'_id': {'$nin': shown_ids}}}, {'$sample': {'size': 1}}
        ]

        person = list(collection.aggregate(pipeline))
        if person:
            person_id = person[0]['_id']
            users_data[user_id]['shown_ids'].append(person_id)
            return person[0]
    except Exception as e:
        logger.error(f"Ошибка получения человека: {e}")
    return None


async def show_person(update: Update, person: Dict):
    text = f"<b>{person.get('name', 'Неизвестно')}</b>\n\n{person.get('bio', 'Нет описания')}"

    keyboard = [["Еще одного", "Главное меню"]]

    photo_url = person.get('photo_url')
    try:
        if photo_url:
            await update.message.reply_photo(
                photo=photo_url, caption=text, parse_mode='HTML',
                reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
            )
            return
    except Exception as e:
        logger.error(f"Ошибка фото: {e}")

    await update.message.reply_text(
        text, parse_mode='HTML',
        reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
    )


async def handle_people_browse(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user_id = update.effective_user.id
    choice = update.message.text

    if "Еще" in choice:
        person = await get_next_person(user_id)
        if person:
            await show_person(update, person)
            return PEOPLE_BROWSE
        await update.message.reply_text("Все биографии прочитаны!")

    await show_main_menu(update)
    return MAIN_MENU


async def get_next_question(user_id: int) -> Optional[Dict]:
    try:
        collection = get_quiz_collection()
        answered_ids = users_data.get(user_id, {}).get('answered_questions', [])

        pipeline = [{'$sample': {'size': 1}}] if not answered_ids else [
            {'$match': {'_id': {'$nin': answered_ids}}}, {'$sample': {'size': 1}}
        ]

        question = list(collection.aggregate(pipeline))
        return question[0] if question else None
    except Exception as e:
        logger.error(f"Ошибка вопроса: {e}")
    return None


async def show_quiz_question(update: Update, question: Dict):
    user_id = update.effective_user.id
    users_data[user_id]['current_question'] = question

    text = f"<b>Вопрос:</b>\n{question['question']}\n\n"
    if users_data[user_id]['total_answered'] > 0:
        score = users_data[user_id]['score']
        total = users_data[user_id]['total_answered']
        text += f"<b>Счет:</b> {score}/{total}\n\n"

    options = question.get('options', [])
    random.shuffle(options)

    keyboard = [options[i:i + 2] for i in range(0, len(options), 2)]

    await update.message.reply_text(
        text, parse_mode='HTML',
        reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True)
    )


async def handle_quiz_answer(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user_id = update.effective_user.id
    user_answer = update.message.text

    if user_id not in users_data or 'current_question' not in users_data[user_id]:
        await show_main_menu(update)
        return MAIN_MENU

    current_question = users_data[user_id]['current_question']
    correct_answer = current_question.get('correct_answer', '')
    users_data[user_id]['total_answered'] += 1

    if user_answer == correct_answer:
        users_data[user_id]['score'] += 1
        result_text = "Правильно!"
    else:
        result_text = f"Неправильно!\nОтвет: {correct_answer}"

    question_id = current_question['_id']
    if question_id not in users_data[user_id]['answered_questions']:
        users_data[user_id]['answered_questions'].append(question_id)

    score = users_data[user_id]['score']
    total = users_data[user_id]['total_answered']

    await update.message.reply_text(
        result_text + f"\n\n<b>Счет:</b> {score}/{total}",
        parse_mode='HTML', reply_markup=ReplyKeyboardRemove()
    )

    keyboard = [["Следующий", "Главное меню"], ["Завершить"]]
    await update.message.reply_text("Дальше?", reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True))
    return QUIZ_RESULT


async def handle_quiz_result(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    user_id = update.effective_user.id
    choice = update.message.text

    if "Следующий" in choice:
        question = await get_next_question(user_id)
        if question:
            await show_quiz_question(update, question)
            return QUIZ_QUESTION
        score = users_data[user_id]['score']
        total = users_data[user_id]['total_answered']
        await update.message.reply_text(f"Все вопросы: {score}/{total}")

    elif "Завершить" in choice or "Главное меню" in choice:
        score = users_data[user_id]['score']
        total = users_data[user_id]['total_answered']
        await update.message.reply_text(f"Результат: {score}/{total}")

    await show_main_menu(update)
    return MAIN_MENU


async def show_main_menu(update: Update):
    keyboard = [["Биографии"], ["Викторина"]]
    await update.message.reply_text("Главное меню:", reply_markup=ReplyKeyboardMarkup(keyboard, resize_keyboard=True))


async def cancel(update: Update, context: ContextTypes.DEFAULT_TYPE) -> int:
    await update.message.reply_text("Возврат в меню...", reply_markup=ReplyKeyboardRemove())
    await show_main_menu(update)
    return MAIN_MENU


def main() -> None:
    """Запуск бота"""
    print("Запуск бота...")
    print(f"MongoDB: {MONGODB_URI}")

    application = Application.builder().token(BOT_TOKEN).build()

    conv_handler = ConversationHandler(
        entry_points=[CommandHandler('start', start)],
        states={
            MAIN_MENU: [MessageHandler(filters.Regex(r'^(Биографии|Викторина)$'), handle_main_menu)],
            PEOPLE_BROWSE: [MessageHandler(filters.Regex(r'^(Еще одного|Главное меню)$'), handle_people_browse)],
            QUIZ_QUESTION: [MessageHandler(filters.TEXT & ~filters.COMMAND, handle_quiz_answer)],
            QUIZ_RESULT: [MessageHandler(filters.Regex(r'^(Следующий|Завершить|Главное меню)$'), handle_quiz_result)],
        },
        fallbacks=[CommandHandler('cancel', cancel)],
    )

    application.add_handler(conv_handler)

    logger.info("Бот запущен!")
    application.run_polling(drop_pending_updates=True)


if __name__ == '__main__':
    main()
