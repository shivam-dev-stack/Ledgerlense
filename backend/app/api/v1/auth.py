from typing import Annotated

from fastapi import APIRouter, Depends

from app.auth.clerk import get_current_user
from app.models.user import User
from app.schemas.auth import AuthenticatedUserRead

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/me", response_model=AuthenticatedUserRead)
def get_authenticated_user(
    current_user: Annotated[User, Depends(get_current_user)],
) -> AuthenticatedUserRead:
    return AuthenticatedUserRead.model_validate(current_user)
