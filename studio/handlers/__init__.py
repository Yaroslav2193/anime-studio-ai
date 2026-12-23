"""Routers. Order matters: menu buttons first so they interrupt any dialog."""
from aiogram import Router

from . import board, characters, library, production, projects, script, system


def build_router() -> Router:
    root = Router()
    menu = Router()
    for module in (projects, characters, library, script, board, production, system):
        module.register_menu(menu)
    root.include_router(menu)
    for module in (projects, characters, library, script, board, production, system):
        root.include_router(module.build())
    return root
