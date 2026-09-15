import importlib

from django.conf import settings


def get_cobrand():
    return importlib.import_module(f"cobrands.{settings.COBRAND}.cobrand")
