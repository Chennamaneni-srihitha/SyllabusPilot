from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.database import get_db
from app.models.user import User
from app.schemas.auth import (
    GoogleAuthRequest,
    LoginRequest,
    RegisterRequest,
    TokenResponse,
    UserOut,
)
from app.utils.security import (
    create_access_token,
    get_current_user,
    hash_password,
    verify_google_id_token,
    verify_password,
)

router = APIRouter(prefix="/api/auth", tags=["Authentication"])


@router.post("/register", response_model=TokenResponse, status_code=status.HTTP_201_CREATED)
def register_user(payload: RegisterRequest, db: Session = Depends(get_db)):
    """Register a new student account with email and password."""
    normalized_email = payload.email.strip().lower()

    existing_user = db.query(User).filter(User.email == normalized_email).first()
    if existing_user is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        )

    user = User(
        email=normalized_email,
        name=payload.name,
        hashed_password=hash_password(payload.password),
        auth_provider="local",
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="An account with this email already exists.",
        ) from exc
    db.refresh(user)

    access_token = create_access_token(user.id)
    return TokenResponse(access_token=access_token, user=user)


@router.post("/login", response_model=TokenResponse)
def login_user(payload: LoginRequest, db: Session = Depends(get_db)):
    """Authenticate an existing student using email and password."""
    normalized_email = payload.email.strip().lower()
    user = db.query(User).filter(User.email == normalized_email).first()

    if (
        user is None
        or user.hashed_password is None
        or not verify_password(payload.password, user.hashed_password)
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password.",
            headers={"WWW-Authenticate": "Bearer"},
        )

    access_token = create_access_token(user.id)
    return TokenResponse(access_token=access_token, user=user)


@router.post("/google", response_model=TokenResponse)
def google_sign_in(payload: GoogleAuthRequest, db: Session = Depends(get_db)):
    """Verify a Google ID token, find or link/create the user, and return a SyllabusPilot JWT."""
    claims = verify_google_id_token(payload.id_token)

    user = db.query(User).filter(User.google_sub == claims["sub"]).first()

    if user is None:
        user = db.query(User).filter(User.email == claims["email"]).first()
        if user is not None:
            if user.google_sub is not None and user.google_sub != claims["sub"]:
                raise HTTPException(
                    status_code=status.HTTP_409_CONFLICT,
                    detail="This email is already linked to another Google account.",
                )
            user.google_sub = claims["sub"]
            if user.auth_provider == "local":
                user.auth_provider = "both"
            db.add(user)
            db.commit()
            db.refresh(user)
        else:
            user = User(
                email=claims["email"],
                name=claims["name"],
                hashed_password=None,
                google_sub=claims["sub"],
                auth_provider="google",
            )
            db.add(user)
            db.commit()
            db.refresh(user)

    access_token = create_access_token(user.id)
    return TokenResponse(access_token=access_token, user=user)


@router.get("/me", response_model=UserOut)
def get_my_profile(current_user: User = Depends(get_current_user)):
    """Return the currently authenticated student's profile."""
    return current_user
