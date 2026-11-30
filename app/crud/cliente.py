from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.crud.busqueda import patron_contiene
from app.exceptions import (
    ClienteConPedidos,
    ClienteNoEncontrado,
    ConsumidorFinalProtegido,
    DocumentoDuplicado,
    DocumentoInvalido,
)
from app.models.cliente import Cliente
from app.models.pedido import Pedido
from app.schemas.cliente import (
    ClienteCreate,
    ClientePatch,
    ClienteUpdate,
    error_de_documento,
    normalizar_documento,
)


def listar(
    db: Session, empresa_id: int, q: str | None = None, activo: bool | None = None
) -> list[Cliente]:
    """"Consumidor final" primero y después por nombre.

    `q` busca en nombre, documento (sin importar puntos ni espacios) y teléfono.
    """
    consulta = select(Cliente).where(Cliente.empresa_id == empresa_id)
    if q is not None and q.strip():
        patron = patron_contiene(q)
        documento = patron_contiene(normalizar_documento(q))
        consulta = consulta.where(
            or_(
                Cliente.nombre.ilike(patron, escape="\\"),
                Cliente.numero_documento.ilike(documento, escape="\\"),
                Cliente.telefono.ilike(patron, escape="\\"),
            )
        )
    if activo is not None:
        consulta = consulta.where(Cliente.activo == activo)
    consulta = consulta.order_by(Cliente.es_consumidor_final.desc(), Cliente.nombre, Cliente.id)
    return list(db.scalars(consulta))


def obtener(db: Session, empresa_id: int, cliente_id: int) -> Cliente:
    cliente = db.scalar(
        select(Cliente).where(Cliente.id == cliente_id, Cliente.empresa_id == empresa_id)
    )
    if cliente is None:
        raise ClienteNoEncontrado()
    return cliente


def crear(db: Session, empresa_id: int, datos: ClienteCreate) -> Cliente:
    _verificar_documento_libre(db, empresa_id, datos.numero_documento)
    cliente = Cliente(**datos.model_dump(), empresa_id=empresa_id)
    db.add(cliente)
    _guardar(db, datos.numero_documento)
    db.refresh(cliente)
    return cliente


def actualizar(db: Session, empresa_id: int, cliente_id: int, datos: ClienteUpdate) -> Cliente:
    return _aplicar_cambios(db, empresa_id, cliente_id, datos.model_dump())


def actualizar_parcial(
    db: Session, empresa_id: int, cliente_id: int, datos: ClientePatch
) -> Cliente:
    return _aplicar_cambios(db, empresa_id, cliente_id, datos.model_dump(exclude_unset=True))


def _aplicar_cambios(db: Session, empresa_id: int, cliente_id: int, cambios: dict) -> Cliente:
    cliente = obtener(db, empresa_id, cliente_id)
    if cliente.es_consumidor_final:
        raise ConsumidorFinalProtegido()
    tipo = cambios.get("tipo_documento", cliente.tipo_documento)
    numero = cambios.get("numero_documento", cliente.numero_documento)
    # Con PATCH puede llegar solo el tipo o solo el número: se revisan juntos.
    mensaje = error_de_documento(tipo, numero)
    if mensaje:
        raise DocumentoInvalido(mensaje)
    if numero != cliente.numero_documento:
        _verificar_documento_libre(db, empresa_id, numero)
    for campo, valor in cambios.items():
        setattr(cliente, campo, valor)
    _guardar(db, numero)
    db.refresh(cliente)
    return cliente


def eliminar(db: Session, empresa_id: int, cliente_id: int) -> None:
    """Uno con pedidos (y por eso, con facturas) no se elimina: se desactiva."""
    cliente = obtener(db, empresa_id, cliente_id)
    if cliente.es_consumidor_final:
        raise ConsumidorFinalProtegido()
    if db.scalar(select(Pedido.id).where(Pedido.cliente_id == cliente.id).limit(1)) is not None:
        raise ClienteConPedidos()
    db.delete(cliente)
    try:
        db.commit()
    except IntegrityError:
        # Otra petición le creó un pedido entre la verificación y el commit.
        db.rollback()
        raise ClienteConPedidos() from None


def _verificar_documento_libre(db: Session, empresa_id: int, numero: str) -> None:
    existe = db.scalar(
        select(Cliente.id)
        .where(Cliente.empresa_id == empresa_id, Cliente.numero_documento == numero)
        .limit(1)
    )
    if existe is not None:
        raise DocumentoDuplicado(numero)


def _guardar(db: Session, numero: str) -> None:
    """Si otra petición usó el documento entre la verificación y el commit, la base lo frena: 409."""
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise DocumentoDuplicado(numero) from None
