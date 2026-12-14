from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.schemas.auth import PreferencesUpdate, UserOut
from app.utils.security import get_current_user

router = APIRouter(prefix="/api/users", tags=["Users"])


@router.patch("/me/preferences", response_model=UserOut)
def update_my_preferences(
    payload: PreferencesUpdate,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    """Update study availability limits and profile settings for the logged-in user."""
    updates = payload.model_dump(exclude_unset=True)
    for field, value in updates.items():
        setattr(current_user, field, value)

    db.add(current_user)
    db.commit()
    db.refresh(current_user)
    return current_user
