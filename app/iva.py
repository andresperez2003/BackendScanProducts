"""Reglas del IVA (f011). El cálculo con redondeo de cada factura llega en f016."""

from app.models.empresa import Empresa
from app.models.product import Product


def porcentaje_aplicable(empresa: Empresa, product: Product) -> int:
    """Porcentaje de IVA que se suma al precio de ese producto (0 = no lleva IVA).

    - IVA desactivado (por defecto): 0 para todos.
    - Activo y "cobrar a todos": el porcentaje de la empresa para todos.
    - Activo sin "cobrar a todos": solo para los productos marcados con aplica_iva.
    """
    if not empresa.iva_activo or empresa.iva_porcentaje is None:
        return 0
    if empresa.iva_todos or product.aplica_iva:
        return empresa.iva_porcentaje
    return 0


def iva_de(base: int, porcentaje: int) -> int:
    """IVA en pesos enteros de una base, redondeado al peso más cercano (0,5 sube).

    Se calcula por ítem (precio × cantidad) y el total es la suma de los ítems,
    así nunca hay diferencias entre el detalle y el total.
    """
    return (base * porcentaje + 50) // 100
