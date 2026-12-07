from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.crud import plan as crud_plan
from app.crud import usuario as crud_usuario
from app.exceptions import IvaSinPorcentaje, UsuarioYaExiste
from app.models.cliente import consumidor_final
from app.models.empresa import Empresa
from app.schemas.empresa import EmpresaCreate, EmpresaPatch, EmpresaUpdate


def crear(db: Session, datos: EmpresaCreate) -> Empresa:
    """Registro público: la empresa y su primer usuario, que es administrador."""
    empresa = Empresa(nombre=datos.nombre)
    # Toda empresa nueva empieza en la demo para probar la lectura de fotos.
    crud_plan.asignar_demo(db, empresa)
    db.add(empresa)
    # El nombre de la persona empieza siendo su usuario; se cambia en /usuarios.
    db.add(crud_usuario.nuevo(empresa, datos.usuario, datos.usuario, datos.contrasena, "admin", datos.correo))
    # f013: toda empresa tiene su cliente "Consumidor final" para las ventas sin datos.
    final = consumidor_final()
    final.empresa = empresa
    db.add(final)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise UsuarioYaExiste(datos.usuario) from None
    db.refresh(empresa)
    return empresa


def obtener(db: Session, empresa_id: int) -> Empresa | None:
    return db.get(Empresa, empresa_id)


def actualizar(db: Session, empresa_id: int, datos: EmpresaUpdate) -> Empresa | None:
    return _aplicar_cambios(db, empresa_id, datos.model_dump())


def actualizar_parcial(db: Session, empresa_id: int, datos: EmpresaPatch) -> Empresa | None:
    return _aplicar_cambios(db, empresa_id, datos.model_dump(exclude_unset=True, exclude_none=True))


def _aplicar_cambios(db: Session, empresa_id: int, cambios: dict) -> Empresa | None:
    empresa = db.get(Empresa, empresa_id)
    if empresa is None:
        return None
    for campo, valor in cambios.items():
        setattr(empresa, campo, valor)
    # Con PATCH se puede activar el IVA sin mandar el porcentaje si ya había
    # uno guardado; si no hay ninguno, la base lo rechazaría con un 500.
    if empresa.iva_activo and empresa.iva_porcentaje is None:
        db.rollback()
        raise IvaSinPorcentaje()
    db.commit()
    db.refresh(empresa)
    return empresa


def eliminar(db: Session, empresa_id: int) -> bool:
    """Borra la empresa con todo lo suyo (usuarios, proveedores, productos…) en cascada."""
    empresa = db.get(Empresa, empresa_id)
    if empresa is None:
        return False
    db.delete(empresa)
    db.commit()
    return True
