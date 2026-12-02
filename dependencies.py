import json
from typing import Optional
from fastapi import Request, Cookie, HTTPException, status, Depends
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from itsdangerous import URLSafeTimedSerializer, BadSignature, SignatureExpired
from jose import JWTError, jwt
from fastapi.templating import Jinja2Templates

from config import settings
from models import TokenData

# Инициализация шаблонизатора Jinja2
templates = Jinja2Templates(directory=str(settings.TEMPLATES_DIR))

# Сериализатор для криптографической подписи кук
serializer = URLSafeTimedSerializer(
    secret_key=settings.SECRET_KEY.get_secret_value(),
    salt="session-cookie-salt"
)

SESSION_MAX_AGE = 86400  # 24 часа


def sign_session_data(user_data: dict) -> str:
    """Создаёт зашифрованную и подписанную строку сессии."""
    return serializer.dumps(user_data)


def unsign_session_data(signed_session: str) -> Optional[dict]:
    """Проверяет подпись и срок действия куки."""
    try:
        data = serializer.loads(signed_session, max_age=SESSION_MAX_AGE)
        return data
    except (BadSignature, SignatureExpired, Exception):
        return None


# === Получение и проверка текущего пользователя ===

async def get_current_user(
        request: Request,
        session: Optional[str] = Cookie(default=None)
) -> dict:
    """
    Извлекает и валидирует пользователя из подписанной cookie-сессии.
    Если кука недействительна, возвращает 401 или редирект на /login (но без петли).
    """
    if not session:
        raise HTTPException(
            status_code=status.HTTP_303_SEE_OTHER,
            headers={"Location": "/login"}
        )

    user_data = unsign_session_data(session)

    if not user_data or not isinstance(user_data, dict):
        raise HTTPException(
            status_code=status.HTTP_303_SEE_OTHER,
            headers={"Location": "/login"}
        )

    return user_data


async def require_subscription(current_user: dict = Depends(get_current_user)) -> dict:
    """Проверяет доступ к функциям единой подписки."""
    from utils import has_active_subscription

    if not has_active_subscription(current_user['id']):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Для этого раздела нужна активная подписка"
        )
    return current_user


# === Устаревшие проверки ролей (оставляем заглушки или удаляем) ===
# Больше нет глобальных ролей 'master'/'player' у аккаунтов.
# Права Мастера теперь проверяются внутри конкретных комнат по master_id.
async def require_master(current_user: dict = Depends(get_current_user)):
    return current_user

async def require_player(current_user: dict = Depends(get_current_user)):
    return current_user


async def require_admin(current_user: dict = Depends(get_current_user)) -> dict:
    """Разрешает административные операции только явно указанным логинам."""
    admins = {
        username.strip().lower()
        for username in settings.ADMIN_USERNAMES.split(",")
        if username.strip()
    }
    if current_user.get("username", "").lower() not in admins:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Недостаточно прав")
    return current_user


# === Проверка прав собственности и присутствия в комнатах ===

def check_character_ownership(char_id: int, username: str) -> dict:
    """Проверяет, принадлежит ли персонаж пользователю."""
    from utils import load_chars

    chars = load_chars(username)
    char = next((c for c in chars if c['id'] == char_id), None)

    if not char:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Персонаж не найден или у вас нет прав на его редактирование"
        )
    return char


async def require_in_room(
        room_id: str,
        current_user: dict = Depends(get_current_user)
):
    """Проверяет, что пользователь имеет доступ к указанной комнате (Мастер или игрок)"""
    from utils import get_db_connection
    import psycopg2.extras

    try:
        room_id_int = int(room_id)
    except (ValueError, TypeError):
        raise HTTPException(status_code=404, detail="Неверный ID комнаты")

    with get_db_connection() as conn:
        with conn.cursor(cursor_factory=psycopg2.extras.RealDictCursor) as cur:
            # Ищем комнату в БД
            cur.execute("SELECT * FROM rooms WHERE id = %s", (room_id_int,))
            room = cur.fetchone()

            if not room:
                raise HTTPException(status_code=404, detail="Комната не найдена")

            # Проверяем, является ли текущий юзер создателем (мастером) этой комнаты
            if room['master_id'] == current_user['id']:
                return room

            # Проверяем, находится ли юзер в таблице участников комнаты (room_players)
            cur.execute(
                "SELECT id FROM room_players WHERE room_id = %s AND user_id = %s",
                (room_id_int, current_user['id'])
            )
            is_player = cur.fetchone()

            if not is_player:
                raise HTTPException(status_code=403, detail="Доступ запрещён")

    return room


# === JWT Авторизация для API ===

security = HTTPBearer(auto_error=False)

async def get_token_credentials(
        credentials: Optional[HTTPAuthorizationCredentials] = Depends(security)
) -> Optional[str]:
    if credentials is None:
        return None
    return credentials.credentials


async def get_current_user_jwt(
        token: Optional[str] = Depends(get_token_credentials)
) -> TokenData:
    if not token:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        payload = jwt.decode(token, settings.SECRET_KEY.get_secret_value(), algorithms=[settings.ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise HTTPException(status_code=401, detail="Invalid token")
        return TokenData(username=username, role="user")
    except JWTError:
        raise HTTPException(status_code=401, detail="Invalid token")
