import sqlite3

from fastapi import APIRouter, Depends, status

from app.api.deps import get_db
from app.api.schemas.projects import ProjectCreate, ProjectList, ProjectOut
from app.conversations import projects as service

router = APIRouter(prefix="/projects", tags=["projects"])


@router.post("", response_model=ProjectOut, status_code=status.HTTP_201_CREATED)
def create_project(body: ProjectCreate, conn: sqlite3.Connection = Depends(get_db)) -> ProjectOut:
    return service.create_project(conn, body)


@router.get("", response_model=ProjectList)
def list_projects(conn: sqlite3.Connection = Depends(get_db)) -> ProjectList:
    return ProjectList(projects=service.list_projects(conn))


@router.get("/{project_id}", response_model=ProjectOut)
def get_project(project_id: str, conn: sqlite3.Connection = Depends(get_db)) -> ProjectOut:
    return service.get_project(conn, project_id)
