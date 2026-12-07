import math
from datetime import timedelta

from fastapi import FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse


class AppError(Exception):
    """Error de dominio que se traduce a una respuesta HTTP."""

    status_code: int = 400
    headers: dict[str, str] | None = None

    def __init__(self, detail: str):
        self.detail = detail
        super().__init__(detail)


class UsuarioYaExiste(AppError):
    """El nombre de usuario ya lo tiene otra persona (es único en todo el sistema)."""

    status_code = 409

    def __init__(self, usuario: str):
        self.usuario = usuario
        super().__init__(f"El usuario '{usuario}' ya está en uso")


class CredencialesInvalidas(AppError):
    """Usuario o contraseña incorrectos (mismo mensaje para ambos casos)."""

    status_code = 401
    headers = {"WWW-Authenticate": "Bearer"}

    def __init__(self):
        super().__init__("Usuario o contraseña incorrectos")


class ContrasenaActualIncorrecta(AppError):
    """Al cambiar la contraseña, la actual no coincide.

    Es 400 y no 401 para que el cliente no lo confunda con un token inválido.
    """

    status_code = 400

    def __init__(self):
        super().__init__("La contraseña actual es incorrecta")


class CuentaBloqueada(AppError):
    """Demasiados intentos fallidos: el usuario queda bloqueado un tiempo."""

    status_code = 429

    def __init__(self, restante: timedelta):
        segundos = max(1, math.ceil(restante.total_seconds()))
        minutos = math.ceil(segundos / 60)
        self.headers = {"Retry-After": str(segundos)}
        super().__init__(
            f"Demasiados intentos fallidos. Intenta de nuevo en {minutos} minuto(s)"
        )


class TokenInvalido(AppError):
    """Falta el token, está expirado, mal firmado o su empresa ya no existe."""

    status_code = 401
    headers = {"WWW-Authenticate": "Bearer"}

    def __init__(self, detail: str = "Token inválido o expirado"):
        super().__init__(detail)


class SinPermiso(AppError):
    """La empresa autenticada intenta ver o modificar otra empresa."""

    status_code = 403

    def __init__(self):
        super().__init__("No tienes permiso sobre esta empresa")


class SoloAdministradores(AppError):
    """Un cajero intenta algo que solo puede hacer un administrador de la empresa (f010)."""

    status_code = 403

    def __init__(self):
        super().__init__("Esta acción es solo para los administradores de la empresa")


class UsuarioDesactivado(AppError):
    """Contraseña correcta, pero el usuario está desactivado.

    Solo se dice después de comprobar la contraseña: no revela qué usuarios existen.
    """

    status_code = 403

    def __init__(self):
        super().__init__("Tu usuario está desactivado. Habla con el administrador de tu empresa")


class UsuarioNoEncontrado(AppError):
    """No existe o es de otra empresa (no se revela cuál de los dos)."""

    status_code = 404

    def __init__(self):
        super().__init__("Usuario no encontrado")


class UltimoAdministrador(AppError):
    """La empresa se quedaría sin ningún administrador activo."""

    status_code = 409

    def __init__(self):
        super().__init__(
            "La empresa debe tener al menos un administrador activo. Nombra otro antes de hacer este cambio"
        )


class RestablecerPropiaContrasena(AppError):
    """Para su propia contraseña, el administrador usa "Cambiar contraseña" (pide la actual)."""

    status_code = 409

    def __init__(self):
        super().__init__('Para cambiar tu propia contraseña usa "Cambiar contraseña"')


ADMIN_SIN_CORREO = "Un administrador necesita correo: es por donde recupera su contraseña"


class AdministradorSinCorreo(AppError):
    """f032: un administrador activo tiene que tener correo (por ahí recupera su contraseña)."""

    status_code = 422

    def __init__(self):
        super().__init__(ADMIN_SIN_CORREO)


class EnlaceRecuperacionInvalido(AppError):
    """f032: el enlace no existe, ya se usó, venció o su usuario está desactivado.

    Un solo mensaje para todos los casos: no revela si el token alguna vez existió.
    """

    status_code = 400

    def __init__(self):
        super().__init__("El enlace para restablecer la contraseña no es válido o ya venció. Pide uno nuevo")


class ProveedorNoEncontrado(AppError):
    """No existe o pertenece a otra empresa (no se revela cuál de los dos)."""

    status_code = 404

    def __init__(self):
        super().__init__("Proveedor no encontrado")


class ProductoNoEncontrado(AppError):
    """No existe o pertenece a otra empresa (no se revela cuál de los dos)."""

    status_code = 404

    def __init__(self):
        super().__init__("Producto no encontrado")


class ProveedorConProductos(AppError):
    """No se puede eliminar un proveedor que todavía tiene productos."""

    status_code = 409

    def __init__(self):
        super().__init__("El proveedor tiene productos asociados")


class SeguimientoNoEncontrado(AppError):
    """No existe o pertenece a otra empresa (no se revela cuál de los dos)."""

    status_code = 404

    def __init__(self):
        super().__init__("Seguimiento no encontrado")


class ProductoConSeguimientos(AppError):
    """No se puede eliminar un producto que todavía tiene seguimientos."""

    status_code = 409

    def __init__(self):
        super().__init__("El producto tiene seguimientos asociados")


class CodigoBarrasDuplicado(AppError):
    """Otro producto de la misma empresa ya tiene ese código de barras (f011)."""

    status_code = 409

    def __init__(self, barcode: str):
        self.barcode = barcode
        super().__init__(f"El código de barras '{barcode}' ya lo tiene otro producto")


class IvaSinPorcentaje(AppError):
    """Se intenta cobrar IVA sin haber dicho cuánto (f011)."""

    status_code = 422

    def __init__(self):
        super().__init__("Para cobrar IVA hay que indicar el porcentaje")


class StockInsuficiente(AppError):
    """El movimiento dejaría el producto con stock negativo (f012, por producto desde f031)."""

    status_code = 409

    def __init__(self, producto: str, disponible: int):
        self.extra = {"disponible": disponible}
        super().__init__(f"No hay suficiente stock de {producto}: quedan {disponible}")


class StockMaximo(AppError):
    """El producto superaría el stock máximo que cabe en la base (f012)."""

    status_code = 409

    def __init__(self):
        super().__init__("El producto superaría el stock máximo permitido")


class ProductoConMovimientos(AppError):
    """Un producto con ajustes o ventas no se borra: se desactiva (f031).

    Si solo tiene entradas (ej. el stock inicial de un producto creado por error), sí se borra.
    """

    status_code = 409

    def __init__(self):
        super().__init__(
            "El producto tiene movimientos de inventario (ajustes o ventas): desactívalo en vez de eliminarlo"
        )


def pesos(valor: int) -> str:
    """43500 → "$ 43.500" (como se escribe en Colombia)."""
    return "$ " + f"{valor:,}".replace(",", ".")


class PedidoNoFacturable(AppError):
    """Solo se factura un pedido en borrador (f016)."""

    status_code = 409


class EmpresaSinDatosFiscales(AppError):
    """Sin NIT o sin dirección no se factura: el comprobante los lleva en el encabezado (f016)."""

    status_code = 409

    def __init__(self, faltan: list[str]):
        self.extra = {"codigo": "datos_empresa", "faltan": faltan}
        nombres = " y ".join({"nit": "el NIT", "direccion": "la dirección"}[campo] for campo in faltan)
        super().__init__(f"Para facturar falta {nombres} de la empresa: complétalo en Mi empresa")


class ProductosNoDisponibles(AppError):
    """Al facturar, uno o más productos están inactivos o no tienen stock (f016, f018).

    Se informan todos juntos, para corregir el pedido de una vez.
    """

    status_code = 409

    def __init__(self, productos: list[dict]):
        self.extra = {"codigo": "productos_no_disponibles", "productos": productos}
        if len(productos) == 1:
            mensaje = productos[0]["mensaje"]
        else:
            mensaje = f"{len(productos)} productos no se pueden vender: " + "; ".join(p["mensaje"] for p in productos)
        super().__init__(mensaje)


class PagosInvalidos(AppError):
    """Los pagos no cuadran con el total o con el saldo (f017)."""

    status_code = 422


class FacturaNoEncontrada(AppError):
    """No existe o pertenece a otra empresa (no se revela cuál de los dos)."""

    status_code = 404

    def __init__(self):
        super().__init__("Comprobante no encontrado")


class FacturaSinSaldo(AppError):
    """El comprobante ya está pagado (o anulado): no recibe más pagos (f017)."""

    status_code = 409


class ClienteNoEncontrado(AppError):
    """No existe o pertenece a otra empresa (no se revela cuál de los dos)."""

    status_code = 404

    def __init__(self):
        super().__init__("Cliente no encontrado")


class DocumentoDuplicado(AppError):
    """Otro cliente de la empresa ya tiene ese número de documento (f013)."""

    status_code = 409

    def __init__(self, numero: str):
        self.numero = numero
        super().__init__(f"Ya hay un cliente con el documento {numero}")


class DocumentoInvalido(AppError):
    """El número no tiene la forma del tipo de documento (f013)."""

    status_code = 422


class ConsumidorFinalProtegido(AppError):
    """El "Consumidor final" de la empresa no se edita ni se elimina (f013)."""

    status_code = 409

    def __init__(self):
        super().__init__('El cliente "Consumidor final" no se puede editar ni eliminar')


class PedidoNoEncontrado(AppError):
    """No existe o pertenece a otra empresa (no se revela cuál de los dos)."""

    status_code = 404

    def __init__(self):
        super().__init__("Pedido no encontrado")


class PedidoNoEditable(AppError):
    """Solo se edita un pedido en borrador (f014)."""

    status_code = 409

    def __init__(self, estado: str):
        super().__init__(f"El pedido está {ESTADO_LEGIBLE.get(estado, estado)}: solo se edita en borrador")


class TransicionInvalida(AppError):
    """El pedido no puede pasar a ese estado desde el actual (f014)."""

    status_code = 409


class ProductoNoVendible(AppError):
    """Inactivo, sin precio o sin stock suficiente: no se puede agregar al pedido (f014)."""

    status_code = 409

    def __init__(self, mensaje: str, product_id: int):
        self.extra = {"product_id": product_id}
        super().__init__(mensaje)


class PedidoNoCancelable(AppError):
    """Solo se cancela un pedido en borrador (f015)."""

    status_code = 409


class SoloSusPedidos(AppError):
    """El cajero solo cancela los borradores que él creó (f015)."""

    status_code = 403

    def __init__(self):
        super().__init__("Solo puedes cancelar los pedidos que tú creaste")


class ClienteInactivo(AppError):
    status_code = 409

    def __init__(self, nombre: str):
        super().__init__(f"El cliente {nombre} está desactivado: actívalo o elige otro")


class ClienteConPedidos(AppError):
    """Un cliente con pedidos no se elimina: se desactiva (f014)."""

    status_code = 409

    def __init__(self):
        super().__init__("El cliente tiene pedidos: desactívalo en vez de eliminarlo")


class ProductoConPedidos(AppError):
    """Un producto que está en pedidos no se elimina: se desactiva (f014)."""

    status_code = 409

    def __init__(self):
        super().__init__("El producto está en pedidos: desactívalo en vez de eliminarlo")


ESTADO_LEGIBLE = {
    "borrador": "en borrador",
    "confirmado": "confirmado",
    "en_camino": "en camino",
    "entregado": "entregado",
    "facturado": "facturado",
    "cancelado": "cancelado",
}


class LoteDuplicado(AppError):
    """El producto ya tiene un seguimiento con ese número de lote."""

    status_code = 409

    def __init__(self, batch: str):
        self.batch = batch
        super().__init__(f"El lote '{batch}' ya existe para este producto")


class FotoInvalida(AppError):
    """El archivo no es una imagen JPEG, PNG o WebP."""

    status_code = 415

    def __init__(self):
        super().__init__("La foto debe ser una imagen JPEG, PNG o WebP")


class FotoMuyGrande(AppError):
    status_code = 413

    def __init__(self, maximo_mb: int):
        super().__init__(f"La foto no puede pesar más de {maximo_mb} MB")


class FotoVacia(AppError):
    status_code = 422

    def __init__(self):
        super().__init__("La foto está vacía")


class LecturaNoConfigurada(AppError):
    """Falta OPENROUTER_API_KEY: no se puede leer la foto automáticamente."""

    status_code = 503

    def __init__(self):
        super().__init__("La lectura automática de fotos no está configurada")


class LecturaFallida(AppError):
    """OpenRouter no respondió, tardó demasiado o devolvió algo que no se entiende."""

    status_code = 502

    def __init__(self, causa: str | None = None, modelo: str | None = None):
        super().__init__(
            "No se pudo leer la foto automáticamente. Inténtalo de nuevo o "
            "ingresa los datos a mano"
        )
        # Para diagnosticar desde la consola del navegador; no se muestra al usuario.
        self.extra = {"causa": causa, "modelo": modelo}


class LecturaSaturada(AppError):
    """OpenRouter respondió 429: está recibiendo demasiadas peticiones."""

    status_code = 429
    headers = {"Retry-After": "30"}

    def __init__(self, modelo: str | None = None):
        super().__init__(
            "El servicio de lectura está ocupado. Espera unos segundos e inténtalo de nuevo"
        )
        self.extra = {"codigo": "lectura_saturada", "modelo": modelo}


class SinLecturas(AppError):
    """La empresa no tiene plan, gastó sus lecturas o el plan venció.

    `codigo` permite al frontend distinguirlo de otros 403; `motivo` es
    "sin_plan", "vencido" o "agotado"; `soporte` es el contacto para adquirir
    o renovar un plan ({"whatsapp": ..., "correo": ...}).
    """

    status_code = 403

    def __init__(self, detail: str, motivo: str, soporte: dict[str, str | None]):
        super().__init__(detail)
        self.extra = {"codigo": "sin_lecturas", "motivo": motivo, "soporte": soporte}


class DemasiadasLecturas(AppError):
    """La empresa superó las lecturas por minuto (LECTURAS_POR_MINUTO)."""

    status_code = 429

    def __init__(self, restante: timedelta):
        segundos = max(1, math.ceil(restante.total_seconds()))
        self.headers = {"Retry-After": str(segundos)}
        super().__init__(
            f"Leíste muchas fotos seguidas. Espera {segundos} segundo(s) e inténtalo de nuevo"
        )
        self.extra = {"codigo": "demasiadas_lecturas"}


class EmpresaNoEncontrada(AppError):
    status_code = 404

    def __init__(self):
        super().__init__("Empresa no encontrada")


class PlanNoEncontrado(AppError):
    status_code = 404

    def __init__(self):
        super().__init__("Plan no encontrado")


class PlanDuplicado(AppError):
    """Ya hay otro plan con ese nombre."""

    status_code = 409

    def __init__(self, nombre: str):
        super().__init__(f"Ya existe un plan llamado '{nombre}'")


class PlanInactivo(AppError):
    """Un plan desactivado no se puede asignar a más empresas."""

    status_code = 409

    def __init__(self, nombre: str):
        super().__init__(f"El plan {nombre} está desactivado: actívalo antes de asignarlo")


async def manejar_app_error(request: Request, exc: AppError) -> JSONResponse:
    return JSONResponse(
        status_code=exc.status_code,
        content={"detail": exc.detail, **getattr(exc, "extra", {})},
        headers=exc.headers,
    )


async def manejar_error_validacion(
    request: Request, exc: RequestValidationError
) -> JSONResponse:
    """Igual que el 422 de FastAPI, pero sin "input".

    "input" repite lo que mandó el cliente, incluida la contraseña, y eso
    puede terminar guardado en logs o herramientas de monitoreo.
    """
    errores = [
        {campo: valor for campo, valor in error.items() if campo != "input"}
        for error in exc.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": jsonable_encoder(errores)})


def registrar_manejadores(app: FastAPI) -> None:
    app.add_exception_handler(AppError, manejar_app_error)
    app.add_exception_handler(RequestValidationError, manejar_error_validacion)
