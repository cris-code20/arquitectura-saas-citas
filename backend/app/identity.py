import os
from functools import lru_cache

import jwt
from fastapi import Header, HTTPException

from .db import DEMO


@lru_cache
def keys():
    return jwt.PyJWKClient(os.environ["ISSUER"] + "/.well-known/jwks.json")


def identity(authorization: str = Header(default="")):
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token:
        raise HTTPException(401, "Inicia sesión")
    if DEMO and token in ("cliente", "otro", "negocio", "norte", "super"):
        return {"sub": token, "super": token == "super"}
    try:
        claims = jwt.decode(
            token,
            keys().get_signing_key_from_jwt(token).key,
            algorithms=["RS256"],
            issuer=os.environ["ISSUER"],
            options={"verify_aud": False, "require": ["exp", "sub", "iss", "iat"]},
        )
        if (
            "openid" in claims.get("scope", "").split()
            and claims.get("token_use") == "access"
            and claims.get("client_id") in os.environ["CLIENT_IDS"].split(",")
        ):
            return {
                "sub": claims["sub"],
                "super": "superadmin" in claims.get("cognito:groups", []),
            }
    except (KeyError, jwt.PyJWTError):
        pass
    raise HTTPException(401, "Sesión inválida")


def operator(user):
    if not user["super"]:
        raise HTTPException(403, "Se requiere superadministración")


def member(c, user, required=True, owner=False):
    ok = bool(
        c.execute(
            "select 1 from members where active and subject=%s and (not %s or role='OWNER')",
            (user["sub"], owner),
        ).fetchone()
    )
    if required and not ok:
        raise HTTPException(403, "No administras esta empresa")
    return ok
