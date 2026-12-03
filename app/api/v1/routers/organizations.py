from fastapi import APIRouter
from sqlalchemy import select

from app.core.dependencies import SessionDep
from app.models import Organization
from app.schemas.auth import OrganizationShort

router = APIRouter(tags=["organizations"])


@router.get("/Organization", response_model=list[OrganizationShort])
async def list_organizations(session: SessionDep):
    """Public list for the login screen: the user picks a learning center before signing in."""
    result = await session.scalars(
        select(Organization).where(Organization.is_active.is_(True)).order_by(Organization.name)
    )
    return result.all()
