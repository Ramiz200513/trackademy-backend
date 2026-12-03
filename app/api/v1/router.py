"""Aggregates all routers.

The code layout is versioned (api/v1), while URLs keep the paths the mobile client already uses
(/api/Auth/login, /api/Lesson/by-schedule, ...). A future v2 gets its own package and URL prefix.
"""

from fastapi import APIRouter

from app.api.v1.routers import academic, assignments, attendance, auth, organizations, portal, schedule, submissions

api_router = APIRouter(prefix="/api")
api_router.include_router(auth.router)
api_router.include_router(organizations.router)
api_router.include_router(academic.router)
api_router.include_router(schedule.router)
api_router.include_router(attendance.router)
api_router.include_router(assignments.router)
api_router.include_router(submissions.router)
api_router.include_router(portal.router)
