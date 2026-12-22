# -*- coding: utf-8 -*-
from .cockpit_ui import COCKPIT_HTML
from .server import MotoDiagController, register_web_routes

__all__ = ["COCKPIT_HTML", "MotoDiagController", "register_web_routes"]
