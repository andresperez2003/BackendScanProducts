from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.crud import inventario as crud_inventario
from app.crud import product as crud_product
from app.dependency import get_db, get_empresa_admin, get_usuario_actual, get_usuario_admin
from app.models.empresa import Empresa
from app.models.product import Product
from app.models.usuario import Usuario
from app.schemas.comun import IdPath, IdQuery
from app.schemas.inventario import AjusteCreate, EntradaCreate, MovimientoRead
from app.schemas.product import (
    CODIGO_MAX,
    ProductCreate,
    ProductPatch,
    ProductRead,
    ProductReadAdmin,
    ProductUpdate,
)

router = APIRouter(prefix="/products", tags=["products"])

# El costo de compra solo lo ve un administrador (f011): al cajero se le
# responde con ProductRead, que no tiene ese campo.
_SEGUN_ROL = {
    200: {
        "description": "Un administrador recibe también `cost`; un cajero no.",
        "model": ProductReadAdmin,
    }
}


def _para(usuario: Usuario, product: Product) -> ProductRead:
    esquema = ProductReadAdmin if usuario.es_admin else ProductRead
    return esquema.model_validate(product)


@router.post("/", response_model=ProductReadAdmin, status_code=201)
def crear_product(
    datos: ProductCreate,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_admin),
):
    """Con `stock_inicial` > 0 registra también su movimiento de entrada (f031)."""
    return crud_product.crear(db, usuario.empresa_id, usuario.id, datos)


@router.get("/", response_model=None, responses=_SEGUN_ROL)
def listar_products(
    supplier_id: IdQuery = None,
    barcode: Annotated[str | None, Query(max_length=CODIGO_MAX)] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    active: bool | None = None,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
) -> list[ProductRead]:
    """Lista los productos de la empresa.

    - `?supplier_id=`: de ese proveedor.
    - `?barcode=`: el producto con ese código exacto (lista de uno o vacía).
    - `?q=`: el texto en el nombre, el SKU o el código de barras.
    - `?active=true|false`: solo los activos o los inactivos.
    """
    products = crud_product.listar(
        db, usuario.empresa_id, supplier_id, barcode=barcode, q=q, active=active
    )
    return [_para(usuario, product) for product in products]


@router.get("/{product_id}", response_model=None, responses=_SEGUN_ROL)
def obtener_product(
    product_id: IdPath,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
) -> ProductRead:
    return _para(usuario, crud_product.obtener(db, usuario.empresa_id, product_id))


@router.put("/{product_id}", response_model=ProductReadAdmin)
def actualizar_product(
    product_id: IdPath,
    datos: ProductUpdate,
    db: Session = Depends(get_db),
    empresa: Empresa = Depends(get_empresa_admin),
):
    return crud_product.actualizar(db, empresa.id, product_id, datos)


@router.patch("/{product_id}", response_model=ProductReadAdmin)
def actualizar_product_parcial(
    product_id: IdPath,
    datos: ProductPatch,
    db: Session = Depends(get_db),
    empresa: Empresa = Depends(get_empresa_admin),
):
    return crud_product.actualizar_parcial(db, empresa.id, product_id, datos)


@router.delete("/{product_id}", status_code=204)
def eliminar_product(
    product_id: IdPath,
    db: Session = Depends(get_db),
    empresa: Empresa = Depends(get_empresa_admin),
):
    """409 si tiene seguimientos, está en pedidos o tiene ajustes o ventas: se desactiva."""
    crud_product.eliminar(db, empresa.id, product_id)


# --- Stock (f031): entradas y ajustes. El historial está en GET /inventario/movimientos. ---


@router.post("/{product_id}/entradas", response_model=MovimientoRead, status_code=201)
def registrar_entrada(
    product_id: IdPath,
    datos: EntradaCreate,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_actual),
):
    """Suma unidades que llegaron (administrador o cajero), con una nota opcional."""
    return crud_inventario.entrada(db, usuario.empresa_id, product_id, usuario.id, datos)


@router.post("/{product_id}/ajustes", response_model=MovimientoRead, status_code=201)
def ajustar_product(
    product_id: IdPath,
    datos: AjusteCreate,
    db: Session = Depends(get_db),
    usuario: Usuario = Depends(get_usuario_admin),
):
    """Suma (cantidad positiva) o resta (negativa) unidades, con su motivo.

    Solo administradores. 409 si el stock quedaría en negativo.
    """
    return crud_inventario.ajustar(db, usuario.empresa_id, product_id, usuario.id, datos)
