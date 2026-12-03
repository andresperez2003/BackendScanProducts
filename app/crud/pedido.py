"""Pedidos de mostrador y a domicilio (f014).

Aquí: borradores, cambios de estado, historial y cancelar (f015). Facturar el
mostrador y confirmar el domicilio (que también lo factura) está en crud/factura.py (f016).
"""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.crud import cliente as crud_cliente
from app.crud import product as crud_product
from app.exceptions import (
    ClienteInactivo,
    PedidoNoCancelable,
    PedidoNoEditable,
    PedidoNoEncontrado,
    ProductoNoVendible,
    SoloSusPedidos,
    TransicionInvalida,
)
from app.iva import porcentaje_aplicable
from app.models.cliente import Cliente
from app.models.empresa import Empresa
from app.models.pedido import Pedido, PedidoHistorial, PedidoItem
from app.models.usuario import Usuario
from app.schemas.pedido import PedidoCreate, PedidoUpdate

# Los cambios que se hacen con POST /pedidos/{id}/estado: (tipo, desde) → hasta.
SIGUIENTE = {
    ("domicilio", "confirmado"): "en_camino",
    ("domicilio", "en_camino"): "entregado",
}

ESTADOS_TEXTO = {
    "borrador": "borrador",
    "confirmado": "confirmado",
    "en_camino": "en camino",
    "entregado": "entregado",
    "facturado": "facturado",
    "cancelado": "cancelado",
}


# ---------------------------------------------------------------- consultar


def obtener(db: Session, empresa_id: int, pedido_id: int, bloquear: bool = False) -> Pedido:
    consulta = select(Pedido).where(Pedido.id == pedido_id, Pedido.empresa_id == empresa_id)
    if bloquear:
        consulta = consulta.with_for_update(of=Pedido).execution_options(populate_existing=True)
    pedido = db.scalar(consulta)
    if pedido is None:
        raise PedidoNoEncontrado()
    return pedido


def listar(
    db: Session,
    empresa_id: int,
    tipo: str | None = None,
    estado: str | None = None,
    cliente_id: int | None = None,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    limite: int = 200,
) -> list[Pedido]:
    """Del más reciente al más viejo. `desde` incluido, `hasta` excluido (sin zona = UTC)."""
    consulta = select(Pedido).where(Pedido.empresa_id == empresa_id)
    if tipo is not None:
        consulta = consulta.where(Pedido.tipo == tipo)
    if estado is not None:
        consulta = consulta.where(Pedido.estado == estado)
    if cliente_id is not None:
        consulta = consulta.where(Pedido.cliente_id == cliente_id)
    if desde is not None:
        consulta = consulta.where(Pedido.created_at >= _con_zona(desde))
    if hasta is not None:
        consulta = consulta.where(Pedido.created_at < _con_zona(hasta))
    return list(db.scalars(consulta.order_by(Pedido.numero.desc()).limit(limite)))


def _con_zona(momento: datetime) -> datetime:
    return momento if momento.tzinfo else momento.replace(tzinfo=UTC)


# ---------------------------------------------------------------- crear y editar


def crear(db: Session, empresa_id: int, usuario_id: int, datos: PedidoCreate) -> Pedido:
    # Bloquea la fila de la empresa hasta el commit: dos pedidos a la vez no
    # reciben el mismo número (el segundo espera y ve el del primero).
    empresa = db.scalar(
        # NO KEY UPDATE, como al facturar (ver crud/factura.py): no choca con las claves foráneas.
        select(Empresa).where(Empresa.id == empresa_id).with_for_update(of=Empresa, key_share=True)
    )
    cliente = _cliente(db, empresa_id, datos.cliente_id)
    ultimo = db.scalar(select(func.max(Pedido.numero)).where(Pedido.empresa_id == empresa_id))
    pedido = Pedido(
        empresa_id=empresa_id,
        numero=(ultimo or 0) + 1,
        estado="borrador",
        usuario_id=usuario_id,
        cliente=cliente,
        **_datos_de_entrega(datos),
    )
    pedido.items = _items(db, empresa, datos, anteriores={})
    pedido.historial = [PedidoHistorial(estado_anterior=None, estado_nuevo="borrador", usuario_id=usuario_id)]
    db.add(pedido)
    db.commit()
    db.refresh(pedido)
    return pedido


def actualizar(
    db: Session, empresa_id: int, pedido_id: int, datos: PedidoUpdate
) -> Pedido:
    pedido = obtener(db, empresa_id, pedido_id, bloquear=True)
    if pedido.estado != "borrador":
        db.rollback()
        raise PedidoNoEditable(pedido.estado)
    empresa = db.get(Empresa, empresa_id)
    pedido.cliente = _cliente(db, empresa_id, datos.cliente_id)
    for campo, valor in _datos_de_entrega(datos).items():
        setattr(pedido, campo, valor)
    # Los que ya estaban conservan su precio e IVA; los nuevos toman los de hoy.
    anteriores = {item.product_id: item for item in pedido.items}
    pedido.items = _items(db, empresa, datos, anteriores)
    pedido.updated_at = func.now()
    db.commit()
    db.refresh(pedido)
    return pedido


def _datos_de_entrega(datos: PedidoCreate) -> dict:
    return {
        "tipo": datos.tipo,
        "direccion_entrega": datos.direccion_entrega,
        "telefono_contacto": datos.telefono_contacto,
        "costo_envio": datos.costo_envio,
        "notas": datos.notas,
    }


def _cliente(db: Session, empresa_id: int, cliente_id: int | None) -> Cliente:
    """El cliente elegido (404 si no es de la empresa) o, sin elegir, "Consumidor final"."""
    if cliente_id is None:
        return db.scalar(
            select(Cliente).where(Cliente.empresa_id == empresa_id, Cliente.es_consumidor_final)
        )
    cliente = crud_cliente.obtener(db, empresa_id, cliente_id)
    if not cliente.activo:
        db.rollback()
        raise ClienteInactivo(cliente.nombre)
    return cliente


def _items(
    db: Session, empresa: Empresa, datos: PedidoCreate, anteriores: dict[int, PedidoItem]
) -> list[PedidoItem]:
    items = []
    for entrada in datos.items:
        product = crud_product.obtener(db, empresa.id, entrada.product_id)  # 404 si es ajeno
        _vendible(db, product, entrada.cantidad)
        anterior = anteriores.get(product.id)
        if anterior is not None:
            anterior.cantidad = entrada.cantidad
            items.append(anterior)
        else:
            items.append(
                PedidoItem(
                    product=product,
                    cantidad=entrada.cantidad,
                    precio_unitario=product.price,
                    iva_porcentaje=porcentaje_aplicable(empresa, product),
                )
            )
    return items


def _vendible(db: Session, product, cantidad: int) -> None:
    """Inactivo, sin precio o sin stock suficiente → 409.

    El stock se revisa al agregar; se descuenta al facturar (f018), con el producto bloqueado.
    """
    mensaje = None
    if not product.active:
        mensaje = f"{product.name} está inactivo: actívalo para venderlo"
    elif product.price == 0:
        mensaje = f"{product.name} no tiene precio: ponle uno para venderlo"
    elif product.stock < cantidad:
        mensaje = f"No hay suficiente stock de {product.name}: quedan {product.stock} {product.unit}"
    if mensaje:
        db.rollback()
        raise ProductoNoVendible(mensaje, product.id)


# ---------------------------------------------------------------- cancelar (f015)


def cancelar(db: Session, empresa_id: int, pedido_id: int, usuario: Usuario, motivo: str) -> Pedido:
    """Cancela un pedido en borrador, con su motivo. No se borra: sigue en la lista.

    No hay stock que liberar: el borrador solo lo validó, no lo reservó (f014).
    Lo facturado (incluido un domicilio confirmado o en camino) se anula con su comprobante (f021).
    """
    pedido = obtener(db, empresa_id, pedido_id, bloquear=True)
    if pedido.estado != "borrador":
        db.rollback()
        raise PedidoNoCancelable(_por_que_no_se_cancela(pedido))
    if not usuario.es_admin and pedido.usuario_id != usuario.id:
        db.rollback()
        raise SoloSusPedidos()
    registrar_estado(pedido, "cancelado", usuario.id, nota=motivo)
    pedido.motivo_cancelacion = motivo
    pedido.cancelado_por = usuario.id
    pedido.cancelado_en = func.now()
    db.commit()
    db.refresh(pedido)
    return pedido


def _por_que_no_se_cancela(pedido: Pedido) -> str:
    if pedido.estado == "cancelado":
        return "El pedido ya está cancelado"
    if pedido.estado == "facturado" or pedido.tipo == "domicilio":
        # Un domicilio confirmado, en camino o entregado ya está facturado (se factura al confirmar).
        return (
            f"El pedido está {ESTADOS_TEXTO[pedido.estado]} y ya tiene comprobante de venta: "
            "para deshacerlo hay que anular el comprobante (f021)"
        )
    return f"Un pedido {ESTADOS_TEXTO[pedido.estado]} no se puede cancelar"


# ---------------------------------------------------------------- estados


def cambiar_estado(
    db: Session, empresa_id: int, pedido_id: int, usuario_id: int, nuevo: str
) -> Pedido:
    """Avanza un domicilio: confirmado → en_camino → entregado. No se saltan estados."""
    pedido = obtener(db, empresa_id, pedido_id, bloquear=True)
    if SIGUIENTE.get((pedido.tipo, pedido.estado)) != nuevo:
        db.rollback()
        raise TransicionInvalida(_por_que_no(pedido, nuevo))
    registrar_estado(pedido, nuevo, usuario_id)
    db.commit()
    db.refresh(pedido)
    return pedido


def registrar_estado(pedido: Pedido, nuevo: str, usuario_id: int, nota: str | None = None) -> None:
    """Cambia el estado y lo deja en el historial (también lo usan f015 y f016). No hace commit."""
    pedido.historial.append(
        PedidoHistorial(estado_anterior=pedido.estado, estado_nuevo=nuevo, usuario_id=usuario_id, nota=nota)
    )
    pedido.estado = nuevo
    pedido.updated_at = func.now()


def _por_que_no(pedido: Pedido, nuevo: str) -> str:
    desde, hacia = ESTADOS_TEXTO[pedido.estado], ESTADOS_TEXTO[nuevo]
    if nuevo in ("confirmado", "facturado"):
        return f"El pedido pasa a {hacia} al facturarlo (POST /pedidos/{{id}}/facturar)"
    if nuevo == "cancelado":
        return "Para cancelar un pedido se usa POST /pedidos/{id}/cancelar (f015)"
    if pedido.tipo == "mostrador":
        return f"Un pedido de mostrador no pasa de {desde} a {hacia}: solo se factura"
    if pedido.estado == "borrador":
        return f"Un domicilio en borrador no pasa a {hacia}: primero se confirma, y eso se hace al facturarlo"
    siguiente = SIGUIENTE.get((pedido.tipo, pedido.estado))
    if siguiente is None:
        return f"Un domicilio {desde} ya no cambia de estado"
    return f"Un domicilio {desde} solo pasa a {ESTADOS_TEXTO[siguiente]}, no a {hacia}"
