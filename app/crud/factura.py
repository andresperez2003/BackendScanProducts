"""Facturar un pedido (f016), sus pagos (f017) y el stock que sale (f018).

Facturar es atómico: el comprobante, sus ítems, los pagos, los movimientos de
venta y el cambio de estado del pedido se guardan juntos o no se guarda nada.
Si algo falla, el rollback también devuelve el número: no quedan huecos.

Orden de los bloqueos, siempre el mismo (así dos ventas nunca se esperan la una
a la otra): la empresa (número consecutivo) → el pedido → los productos por id.
"""

from datetime import UTC, datetime

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.crud import inventario as crud_inventario
from app.crud import pedido as crud_pedido
from app.exceptions import (
    EmpresaSinDatosFiscales,
    FacturaNoEncontrada,
    FacturaSinSaldo,
    PagosInvalidos,
    PedidoNoFacturable,
    ProductosNoDisponibles,
    pesos,
)
from app.models.empresa import Empresa
from app.models.factura import Factura, FacturaItem, Pago
from app.models.pedido import Pedido
from app.schemas.factura import Facturar, PagoIn

# El pedido, después de facturarlo: el mostrador queda facturado; el domicilio,
# confirmado (después va en camino y entregado, f014).
ESTADO_AL_FACTURAR = {"mostrador": "facturado", "domicilio": "confirmado"}


# ---------------------------------------------------------------- facturar


def facturar(db: Session, empresa_id: int, pedido_id: int, usuario_id: int, datos: Facturar) -> Factura:
    empresa = _bloquear_empresa(db, empresa_id)
    pedido = crud_pedido.obtener(db, empresa_id, pedido_id, bloquear=True)
    factura = facturar_pedido(db, empresa, pedido, usuario_id, datos.pagos)
    db.commit()
    db.refresh(factura)
    return factura


def facturar_pedido(
    db: Session, empresa: Empresa, pedido: Pedido, usuario_id: int, pagos: list[PagoIn]
) -> Factura:
    """Crea el comprobante del pedido. No hace commit (el POS, f019, lo usará en su
    propia transacción). La empresa y el pedido ya deben estar bloqueados."""
    if pedido.estado != "borrador":
        db.rollback()
        raise PedidoNoFacturable(_por_que_no_se_factura(pedido))
    faltan = [campo for campo in ("nit", "direccion") if not getattr(empresa, campo)]
    if faltan:
        db.rollback()
        raise EmpresaSinDatosFiscales(faltan)
    _revisar_pagos(db, pagos, pedido.total, pedido.cliente.es_consumidor_final, al_facturar=True)
    productos = _bloquear_productos(db, empresa.id, pedido)

    numero = (db.scalar(select(func.max(Factura.numero)).where(Factura.empresa_id == empresa.id)) or 0) + 1
    factura = _comprobante(empresa, pedido, usuario_id, numero)
    factura.pagos = [_pago(empresa.id, usuario_id, pago) for pago in pagos]
    factura.recalcular_pago()
    db.add(factura)

    nota = f"Comprobante N.º {numero}"
    for item in pedido.items:
        crud_inventario.registrar(
            db, productos[item.product_id], "venta", -item.cantidad, usuario_id, nota, factura=factura
        )
    crud_pedido.registrar_estado(pedido, ESTADO_AL_FACTURAR[pedido.tipo], usuario_id, nota=nota)
    return factura


def _bloquear_empresa(db: Session, empresa_id: int) -> Empresa:
    """La misma fila que bloquea crear un pedido: dos ventas no reciben el mismo número.

    FOR NO KEY UPDATE (key_share): dos ventas igual se esperan, pero no choca con la
    revisión de las claves foráneas hacia la empresa. Con FOR UPDATE, un ajuste que
    ya tenía bloqueado un producto se quedaba esperando a la venta al guardar su
    movimiento, y la venta a él: deadlock (test_concurrencia).
    """
    return db.scalar(
        select(Empresa)
        .where(Empresa.id == empresa_id)
        .with_for_update(of=Empresa, key_share=True)
        .execution_options(populate_existing=True)
    )


def _por_que_no_se_factura(pedido: Pedido) -> str:
    if pedido.estado == "cancelado":
        return "El pedido está cancelado: no se puede facturar"
    if pedido.factura is not None:
        return f"El pedido ya tiene el comprobante N.º {pedido.factura.numero}"
    return f"Solo se factura un pedido en borrador (este está {crud_pedido.ESTADOS_TEXTO[pedido.estado]})"


def _bloquear_productos(db: Session, empresa_id: int, pedido: Pedido) -> dict:
    """Bloquea los productos del pedido, ordenados por id, y revisa que se puedan vender.

    Inactivo (decisión del 3 dic 2026: no se factura aunque el pedido ya lo tuviera)
    o sin stock suficiente → 409 con todos los que fallan, para corregir de una vez.
    El precio no se revisa: quedó guardado en el pedido.
    """
    productos, problemas = {}, []
    for item in sorted(pedido.items, key=lambda i: i.product_id):
        product = crud_inventario.bloquear_producto(db, empresa_id, item.product_id)
        productos[product.id] = product
        if not product.active:
            mensaje = f"{product.name} está inactivo: quítalo del pedido o actívalo"
        elif product.stock < item.cantidad:
            mensaje = f"No hay suficiente stock de {product.name}: pides {item.cantidad} y quedan {product.stock} {product.unit}"
        else:
            continue
        problemas.append(
            {"product_id": product.id, "nombre": product.name, "pedido": item.cantidad,
             "disponible": product.stock, "activo": product.active, "mensaje": mensaje}
        )
    if problemas:
        db.rollback()
        raise ProductosNoDisponibles(problemas)
    return productos


def _comprobante(empresa: Empresa, pedido: Pedido, usuario_id: int, numero: int) -> Factura:
    """El comprobante con la copia de la empresa, del cliente y de cada producto."""
    cliente = pedido.cliente
    return Factura(
        empresa_id=empresa.id,
        numero=numero,
        pedido_id=pedido.id,
        cliente_id=cliente.id,
        usuario_id=usuario_id,
        empresa_nombre=empresa.nombre,
        empresa_nit=empresa.nit,
        empresa_direccion=empresa.direccion,
        empresa_telefono=empresa.telefono,
        cliente_nombre=cliente.nombre,
        cliente_tipo_documento=cliente.tipo_documento,
        cliente_numero_documento=cliente.numero_documento,
        cliente_direccion=cliente.direccion,
        cliente_telefono=cliente.telefono,
        subtotal=pedido.subtotal,
        iva_total=pedido.iva_total,
        descuento_total=0,
        costo_envio=pedido.costo_envio,
        total=pedido.total,
        items=[
            FacturaItem(
                product_id=item.product_id,
                nombre=item.product.name,
                unidad=item.product.unit,
                cantidad=item.cantidad,
                precio_unitario=item.precio_unitario,
                iva_porcentaje=item.iva_porcentaje,
                subtotal=item.subtotal,
                iva=item.iva,
                total=item.total,
            )
            for item in pedido.items
        ],
    )


# ---------------------------------------------------------------- pagos (f017)


def _revisar_pagos(db: Session, pagos: list[PagoIn], debe: int, consumidor_final: bool, al_facturar: bool) -> None:
    """Nunca más de lo que se debe. "Consumidor final" no tiene cuenta: paga todo al facturar."""
    suma = sum(pago.monto for pago in pagos)
    mensaje = None
    if suma > debe:
        que = "el total" if al_facturar else "el saldo"
        mensaje = f"Los pagos suman {pesos(suma)} y {que} es {pesos(debe)}: no se puede pagar de más"
    elif al_facturar and consumidor_final and suma != debe:
        mensaje = (
            f'"Consumidor final" paga el total ({pesos(debe)}): no tiene cuenta para dejarle saldo. '
            "Para que quede debiendo, elige o crea el cliente"
        )
    if mensaje:
        db.rollback()
        raise PagosInvalidos(mensaje)


def _pago(empresa_id: int, usuario_id: int, pago: PagoIn) -> Pago:
    efectivo = pago.metodo == "efectivo"
    recibido = (pago.recibido or pago.monto) if efectivo else None
    return Pago(
        empresa_id=empresa_id,
        metodo=pago.metodo,
        monto=pago.monto,
        recibido=recibido,
        cambio=recibido - pago.monto if efectivo else None,
        referencia=pago.referencia,
        usuario_id=usuario_id,
    )


def registrar_pagos(
    db: Session, empresa_id: int, factura_id: int, usuario_id: int, pagos: list[PagoIn]
) -> Factura:
    """Pagos después de facturar: la contraentrega o un abono del cliente a su cuenta."""
    factura = obtener(db, empresa_id, factura_id, bloquear=True)
    if factura.estado == "anulada":
        db.rollback()
        raise FacturaSinSaldo(f"El comprobante N.º {factura.numero} está anulado: no recibe pagos")
    if factura.saldo == 0:
        db.rollback()
        raise FacturaSinSaldo(f"El comprobante N.º {factura.numero} ya está pagado")
    _revisar_pagos(db, pagos, factura.saldo, consumidor_final=False, al_facturar=False)
    factura.pagos.extend(_pago(empresa_id, usuario_id, pago) for pago in pagos)
    factura.recalcular_pago()
    db.commit()
    db.refresh(factura)
    return factura


# ---------------------------------------------------------------- consultar


def obtener(db: Session, empresa_id: int, factura_id: int, bloquear: bool = False) -> Factura:
    consulta = select(Factura).where(Factura.id == factura_id, Factura.empresa_id == empresa_id)
    if bloquear:
        consulta = consulta.with_for_update(of=Factura).execution_options(populate_existing=True)
    factura = db.scalar(consulta)
    if factura is None:
        raise FacturaNoEncontrada()
    return factura


def listar(
    db: Session,
    empresa_id: int,
    desde: datetime | None = None,
    hasta: datetime | None = None,
    cliente_id: int | None = None,
    usuario_id: int | None = None,
    estado: str | None = None,
    estado_pago: str | None = None,
    con_saldo: bool | None = None,
    limite: int = 200,
) -> list[Factura]:
    """Del más reciente al más viejo (por número). `desde` incluido, `hasta` excluido (sin zona = UTC)."""
    consulta = select(Factura).where(Factura.empresa_id == empresa_id)
    if desde is not None:
        consulta = consulta.where(Factura.created_at >= _con_zona(desde))
    if hasta is not None:
        consulta = consulta.where(Factura.created_at < _con_zona(hasta))
    if cliente_id is not None:
        consulta = consulta.where(Factura.cliente_id == cliente_id)
    if usuario_id is not None:
        consulta = consulta.where(Factura.usuario_id == usuario_id)
    if estado is not None:
        consulta = consulta.where(Factura.estado == estado)
    if estado_pago is not None:
        consulta = consulta.where(Factura.estado_pago == estado_pago)
    if con_saldo is not None:
        consulta = consulta.where((Factura.pagado < Factura.total) == con_saldo)
    return list(db.scalars(consulta.order_by(Factura.numero.desc()).limit(limite)))


def _con_zona(momento: datetime) -> datetime:
    return momento if momento.tzinfo else momento.replace(tzinfo=UTC)
