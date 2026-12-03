
# =====================================
# NOTIFICACIONES PUSH - PARROQUIAAPP
# =====================================

from datetime import datetime, timezone, date
from zoneinfo import ZoneInfo
import re

from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, UploadFile, File, Form
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from ..db import get_db
from .. import models

from ..firebase_service import enviar_notificaciones_multiples
from firebase_admin import app_check
from ..firebase_service import inicializar_firebase
from ..security import (
    exigir_administrador,
    validar_csrf_formulario
)

from slowapi import Limiter
from slowapi.util import get_remote_address


# =====================================
# LIMITADOR DE SOLICITUDES
# =====================================

limiter = Limiter(
    key_func=get_remote_address
)


router = APIRouter(
    prefix="/notificaciones",
    tags=["Notificaciones Push"]
)

# =====================================
# IMÁGENES DE NOTIFICACIONES GENERALES
# =====================================

IMAGENES_DIR = Path("/var/data/notificaciones/imagenes")

MAX_IMAGEN_BYTES = 5 * 1024 * 1024

FORMATOS_IMAGEN = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp"
}

FIRMAS_IMAGEN = {
    ".jpg": lambda b: b.startswith(b"\xff\xd8\xff"),
    ".png": lambda b: b.startswith(b"\x89PNG\r\n\x1a\n"),
    ".webp": lambda b: (
        b.startswith(b"RIFF") and b[8:12] == b"WEBP"
    )
}

# =====================================
# GUARDAR IMAGEN DE NOTIFICACIÓN
# =====================================

async def guardar_imagen_notificacion(imagen: UploadFile):

    extension = FORMATOS_IMAGEN.get(imagen.content_type)

    if not extension:
        raise HTTPException(
            status_code=400,
            detail="Solo se permiten imágenes JPG, PNG o WebP."
        )

    datos = await imagen.read(MAX_IMAGEN_BYTES + 1)

    if len(datos) > MAX_IMAGEN_BYTES:
        raise HTTPException(
            status_code=413,
            detail="La imagen supera el límite de 5 MB."
        )

    if not datos or not FIRMAS_IMAGEN[extension](datos):
        raise HTTPException(
            status_code=400,
            detail="El archivo no es una imagen válida."
        )

    IMAGENES_DIR.mkdir(parents=True, exist_ok=True)

    nombre = f"{uuid4().hex}{extension}"
    ruta = IMAGENES_DIR / nombre

    try:
        with open(ruta, "xb") as archivo:
            archivo.write(datos)
    except OSError:
        raise HTTPException(
            status_code=500,
            detail="No se pudo guardar la imagen."
        )

    return f"/media/notificaciones/{nombre}"

# =====================================
# SUBIR IMAGEN DESDE ADMINISTRACIÓN
# =====================================

@router.post("/subir-imagen")
async def subir_imagen_notificacion(
    request: Request,
    imagen: UploadFile = File(...),
    csrf_token: str = Form(...),
    csrf_firma: str = Form(...),
    admin: bool = Depends(exigir_administrador)
):
    comprobar_seguridad_envio(
        request,
        csrf_token,
        csrf_firma
    )

    imagen_url = await guardar_imagen_notificacion(imagen)

    return {
        "imagen_url": imagen_url
    }


# =====================================
# DATOS DE REGISTRO
# =====================================

class DispositivoDatos(BaseModel):
    token: str = Field(min_length=20, max_length=512)
    plataforma: str = "android"


# =====================================
# DATOS PARA ENVIAR NOTIFICACIONES
# =====================================

class NotificacionDatos(BaseModel):
    titulo: str = Field(
        min_length=1,
        max_length=100
    )

    mensaje: str = Field(
        min_length=1,
        max_length=500
    )

    destino: str = Field(
        default="/",
        max_length=200
    )

    tipo_envio: str = Field(default="ahora")
    programado_at: str | None = None
    imagen_url: str | None = None
    fecha_actividad: date | None = None
    finaliza_at: str | None = None

    csrf_token: str = Field(min_length=1)
    csrf_firma: str = Field(min_length=1)


# =====================================
# VALIDAR SEGURIDAD DEL ENVÍO
# =====================================

def comprobar_seguridad_envio(
    request: Request,
    csrf_token: str,
    csrf_firma: str
):
    exigir_administrador(request)

    validar_csrf_formulario(
        request,
        csrf_token,
        csrf_firma
    )

    return True


# =====================================
# VERIFICAR TOKEN FIREBASE APP CHECK
# =====================================

def verificar_app_check(request: Request):

    token = request.headers.get("X-Firebase-AppCheck")

    if not token:
        raise HTTPException(
            status_code=401,
            detail="Falta el token de App Check."
        )

    try:
        inicializar_firebase()
        app_check.verify_token(token)

    except Exception:
        raise HTTPException(
            status_code=401,
            detail="Token de App Check no válido."
        )

    return True


# =====================================
# REGISTRAR DISPOSITIVO
# =====================================

@router.post("/registrar")
@limiter.limit("5/minute")
def registrar_dispositivo(
    request: Request,
    datos: DispositivoDatos,
    db: Session = Depends(get_db),
    app_check_valido: bool = Depends(verificar_app_check)
):

    if datos.plataforma != "android":
        raise HTTPException(
            status_code=400,
            detail="Plataforma no permitida."
        )

    dispositivo = (
        db.query(models.DispositivoPush)
        .filter(
            models.DispositivoPush.token == datos.token
        )
        .first()
    )

    if dispositivo:

        dispositivo.activo = True
        dispositivo.actualizado_at = datetime.utcnow()

        db.commit()

        return {
            "mensaje": "Dispositivo actualizado correctamente."
        }

    nuevo_dispositivo = models.DispositivoPush(
        token=datos.token,
        plataforma="android",
        activo=True
    )

    try:
        db.add(nuevo_dispositivo)
        db.commit()

    except IntegrityError:
        db.rollback()

        return {
            "mensaje": "El dispositivo ya estaba registrado."
        }

    return {
        "mensaje": "Dispositivo registrado correctamente."
    }

# =====================================
# CONVERTIR PROGRAMACIÓN DE CANARIAS A UTC
# =====================================

def convertir_programacion_utc(fecha_texto: str) -> datetime:
    try:
        fecha_local = datetime.fromisoformat(fecha_texto)
    except (ValueError, TypeError):
        raise HTTPException(
            status_code=400,
            detail="La fecha y hora de programación no son válidas."
        )

    if fecha_local.tzinfo is not None:
        raise HTTPException(
            status_code=400,
            detail="Introduce la fecha y hora local de Canarias."
        )

    zona_canarias = ZoneInfo("Atlantic/Canary")

    # Comprobar que la hora existe y no es ambigua
    opciones = []

    for fold in (0, 1):
        fecha_zona = fecha_local.replace(
            tzinfo=zona_canarias,
            fold=fold
        )

        fecha_utc = fecha_zona.astimezone(timezone.utc)

        if fecha_utc.astimezone(zona_canarias).replace(
            tzinfo=None
        ) == fecha_local:
            opciones.append(fecha_utc)

    opciones = list(set(opciones))

    if len(opciones) != 1:
        raise HTTPException(
            status_code=400,
            detail="La hora seleccionada es inexistente o ambigua por el cambio horario."
        )

    fecha_utc = opciones[0]

    if fecha_utc <= datetime.now(timezone.utc):
        raise HTTPException(
            status_code=400,
            detail="La fecha y hora deben ser posteriores a la actual."
        )

    return fecha_utc.replace(tzinfo=None)



def convertir_fecha_actividad_utc(fecha_texto: str) -> datetime:
    """Convierte una fecha local canaria a UTC sin exigir que sea futura."""
    try:
        fecha_local = datetime.fromisoformat(fecha_texto)
    except (ValueError, TypeError):
        raise HTTPException(status_code=400, detail="Fecha de finalización no válida.")

    if fecha_local.tzinfo is not None:
        raise HTTPException(status_code=400, detail="Introduce la hora local de Canarias.")

    zona = ZoneInfo("Atlantic/Canary")
    posibilidades = set()
    for fold in (0, 1):
        candidata = fecha_local.replace(tzinfo=zona, fold=fold)
        utc = candidata.astimezone(timezone.utc)
        if utc.astimezone(zona).replace(tzinfo=None) == fecha_local:
            posibilidades.add(utc)

    if len(posibilidades) != 1:
        raise HTTPException(
            status_code=400,
            detail="La hora de finalización es inexistente o ambigua por el cambio horario."
        )
    return posibilidades.pop().replace(tzinfo=None)


# =====================================
# ENVIAR NOTIFICACIONES DESDE ADMIN
# =====================================

@router.post("/enviar")
def enviar_notificacion_admin(
    request: Request,
    datos: NotificacionDatos,
    db: Session = Depends(get_db),
    admin: bool = Depends(exigir_administrador)
):

    comprobar_seguridad_envio(
        request,
        datos.csrf_token,
        datos.csrf_firma
    )

    titulo = datos.titulo.strip()
    mensaje = datos.mensaje.strip()
    destino = datos.destino.strip()
    tipo_envio = datos.tipo_envio.strip()

    # =====================================
    # VALIDAR TIPO DE ENVÍO
    # =====================================

    if tipo_envio not in {"ahora", "programar"}:
        raise HTTPException(
            status_code=400,
            detail="Tipo de envío no permitido."
        )

    # =====================================
    # VALIDAR DESTINO Y FECHAS DE ACTIVIDAD
    # =====================================

    es_actividad = datos.fecha_actividad is not None or datos.finaliza_at is not None
    fecha_actividad = None
    finaliza_at = None

    if es_actividad:
        if datos.fecha_actividad is None or not datos.finaliza_at:
            raise HTTPException(
                status_code=400,
                detail="Indica la fecha de la actividad y su finalización."
            )

        fecha_actividad = datos.fecha_actividad
        finaliza_at = convertir_fecha_actividad_utc(datos.finaliza_at)
        ahora = datetime.now(timezone.utc).replace(tzinfo=None)
        if finaliza_at <= ahora:
            raise HTTPException(status_code=400, detail="La actividad ya ha finalizado.")

        # La fecha de finalización debe corresponder al día de la
        # actividad o a uno posterior, en horario de Canarias.
        final_canarias = finaliza_at.replace(tzinfo=timezone.utc).astimezone(
            ZoneInfo("Atlantic/Canary")
        ).date()
        if final_canarias < fecha_actividad:
            raise HTTPException(
                status_code=400,
                detail="La finalización no puede preceder a la actividad."
            )

        # El destino definitivo se asigna al crear el registro.
        destino = "/"
    elif destino not in {"/", "/oracion-del-dia"}:
        raise HTTPException(
            status_code=400,
            detail="Destino de notificación no permitido."
        )

    # =====================================
    # VALIDAR TÍTULO Y MENSAJE
    # =====================================

    if not titulo or not mensaje:
        raise HTTPException(
            status_code=400,
            detail="El título y el mensaje son obligatorios."
        )

        # =====================================
    # VALIDAR IMAGEN OPCIONAL
    # =====================================

    imagen_url = datos.imagen_url

    if imagen_url is not None:
        if not re.fullmatch(
            r"/media/notificaciones/[0-9a-f]{32}\.(jpg|png|webp)",
            imagen_url
        ):
            raise HTTPException(
                status_code=400,
                detail="La imagen de la notificación no es válida."
            )

    # =====================================
    # GUARDAR NOTIFICACIÓN PROGRAMADA
    # =====================================

    if tipo_envio == "programar":

        if not datos.programado_at:
            raise HTTPException(
                status_code=400,
                detail="Debes indicar la fecha y hora de programación."
            )

        fecha_utc = convertir_programacion_utc(
            datos.programado_at
        )

        if es_actividad and fecha_utc >= finaliza_at:
            raise HTTPException(
                status_code=400,
                detail="El recordatorio debe enviarse antes de finalizar la actividad."
            )

        nueva_notificacion = models.NotificacionGeneral(
            titulo=titulo,
            mensaje=mensaje,
            destino=destino,
            imagen_url=imagen_url,
            fecha_actividad=fecha_actividad,
            finaliza_at=finaliza_at,
            programado_at=fecha_utc,
            estado="pendiente"
        )

        db.add(nueva_notificacion)
        db.flush()
        if es_actividad:
            nueva_notificacion.destino = f"/actividad/{nueva_notificacion.id}"
        db.commit()

        return {
            "mensaje": "Notificación programada correctamente.",
            "programada": True,
            "enviados": 0,
            "fallidos": 0
        }

    # Registrar también las actividades de envío inmediato para
    # que puedan consultarse desde la pantalla principal.
    if es_actividad:
        nueva_notificacion = models.NotificacionGeneral(
            titulo=titulo,
            mensaje=mensaje,
            destino="/",
            imagen_url=imagen_url,
            fecha_actividad=fecha_actividad,
            finaliza_at=finaliza_at,
            programado_at=datetime.now(timezone.utc).replace(tzinfo=None),
            estado="procesando",
            intentos=1,
            iniciado_at=datetime.now(timezone.utc).replace(tzinfo=None)
        )
        db.add(nueva_notificacion)
        db.flush()
        destino = f"/actividad/{nueva_notificacion.id}"
        nueva_notificacion.destino = destino
        db.commit()

    # =====================================
    # OBTENER DISPOSITIVOS ACTIVOS
    # =====================================

    dispositivos = (
        db.query(models.DispositivoPush)
        .filter(models.DispositivoPush.activo.is_(True))
        .all()
    )

    if not dispositivos:
        if es_actividad:
            nueva_notificacion.estado = "enviada"
            nueva_notificacion.enviado_at = datetime.now(timezone.utc).replace(tzinfo=None)
            db.commit()
        return {
            "mensaje": "No hay dispositivos registrados.",
            "enviados": 0,
            "fallidos": 0
        }

    tokens = [
        dispositivo.token
        for dispositivo in dispositivos
    ]

    # =====================================
    # ENVIAR NOTIFICACIÓN INMEDIATA
    # =====================================

    imagen_firebase = (
        "https://parroquiaapp.onrender.com" + imagen_url
        if imagen_url
        else None
    )

    try:
        resultado = enviar_notificaciones_multiples(
            tokens,
            titulo,
            mensaje,
            destino=destino,
            imagen_url=imagen_firebase
        )
    except Exception as error:
        # El resultado de Firebase puede ser incierto si se interrumpe
        # el envío. No reintentar automáticamente: evitar duplicados.
        db.rollback()
        if es_actividad:
            registro = db.get(models.NotificacionGeneral, nueva_notificacion.id)
            if registro is not None:
                registro.estado = "revision"
                registro.ultimo_error = (
                    "Envío inmediato interrumpido o sin confirmación: "
                    + str(error)[:400]
                )[:500]
                db.commit()
        raise HTTPException(
            status_code=503,
            detail=(
                "No se pudo confirmar el envío. "
                "Comprueba el estado antes de intentar repetirlo."
            )
        ) from error

    # =====================================
    # DESACTIVAR TOKENS INVÁLIDOS
    # =====================================

    if resultado["tokens_invalidos"]:
        (
            db.query(models.DispositivoPush)
            .filter(
                models.DispositivoPush.token.in_(
                    resultado["tokens_invalidos"]
                )
            )
            .update(
                {models.DispositivoPush.activo: False},
                synchronize_session=False
            )
        )

        db.commit()

    if es_actividad:
        nueva_notificacion.enviados = resultado["enviados"]
        nueva_notificacion.fallidos = resultado["fallidos"]
        nueva_notificacion.estado = (
            "enviada" if resultado["fallidos"] == 0 else "parcial"
        )
        nueva_notificacion.enviado_at = datetime.now(timezone.utc).replace(tzinfo=None)
        db.commit()

    return {
        "mensaje": "Proceso de envío finalizado.",
        "enviados": resultado["enviados"],
        "fallidos": resultado["fallidos"]
    }

# =====================================
# CANCELAR NOTIFICACIÓN PROGRAMADA
# =====================================

class CancelacionNotificacionDatos(BaseModel):
    csrf_token: str = Field(min_length=1)
    csrf_firma: str = Field(min_length=1)


@router.post("/{notificacion_id}/cancelar")
def cancelar_notificacion_admin(
    notificacion_id: int,
    request: Request,
    datos: CancelacionNotificacionDatos,
    db: Session = Depends(get_db),
    admin: bool = Depends(exigir_administrador)
):
    comprobar_seguridad_envio(
        request,
        datos.csrf_token,
        datos.csrf_firma
    )

    actualizadas = (
        db.query(models.NotificacionGeneral)
        .filter(
            models.NotificacionGeneral.id == notificacion_id,
            models.NotificacionGeneral.estado == "pendiente"
        )
        .update(
            {
                models.NotificacionGeneral.estado: "cancelada"
            },
            synchronize_session=False
        )
    )

    db.commit()

    if actualizadas != 1:
        raise HTTPException(
            status_code=409,
            detail=(
                "No se puede cancelar esta notificación. "
                "Puede que ya se haya enviado o esté procesándose."
            )
        )

    return {
        "mensaje": "Notificación cancelada correctamente."
    }

# =====================================
# MODIFICAR NOTIFICACIÓN PENDIENTE
# =====================================

class ModificacionNotificacionDatos(NotificacionDatos):
    pass


@router.put("/{notificacion_id}/modificar")
def modificar_notificacion_admin(
    notificacion_id: int,
    request: Request,
    datos: ModificacionNotificacionDatos,
    db: Session = Depends(get_db),
    admin: bool = Depends(exigir_administrador)
):
    comprobar_seguridad_envio(
        request,
        datos.csrf_token,
        datos.csrf_firma
    )

    if datos.tipo_envio != "programar" or not datos.programado_at:
        raise HTTPException(
            status_code=400,
            detail="La modificación requiere una fecha de envío programada."
        )

    titulo = datos.titulo.strip()
    mensaje = datos.mensaje.strip()

    if not titulo or not mensaje:
        raise HTTPException(
            status_code=400,
            detail="El título y el mensaje son obligatorios."
        )

    fecha_envio = convertir_programacion_utc(datos.programado_at)

    es_actividad = (
        datos.fecha_actividad is not None
        or datos.finaliza_at is not None
    )

    fecha_actividad = None
    finaliza_at = None

    if es_actividad:
        if datos.fecha_actividad is None or not datos.finaliza_at:
            raise HTTPException(
                status_code=400,
                detail="Indica la fecha y la finalización de la actividad."
            )

        fecha_actividad = datos.fecha_actividad
        finaliza_at = convertir_fecha_actividad_utc(datos.finaliza_at)

        fecha_local_fin = finaliza_at.replace(
            tzinfo=timezone.utc
        ).astimezone(ZoneInfo("Atlantic/Canary")).date()

        if fecha_local_fin < fecha_actividad:
            raise HTTPException(
                status_code=400,
                detail="La finalización no puede preceder a la actividad."
            )

        if fecha_envio >= finaliza_at:
            raise HTTPException(
                status_code=400,
                detail="El envío debe realizarse antes de finalizar la actividad."
            )

    elif datos.destino not in {"/", "/oracion-del-dia"}:
        raise HTTPException(
            status_code=400,
            detail="Destino no permitido."
        )

    if datos.imagen_url is not None and not re.fullmatch(
        r"/media/notificaciones/[0-9a-f]{32}\.(jpg|png|webp)",
        datos.imagen_url
    ):
        raise HTTPException(
            status_code=400,
            detail="La imagen no es válida."
        )

    cambios = {
        models.NotificacionGeneral.titulo: titulo,
        models.NotificacionGeneral.mensaje: mensaje,
        models.NotificacionGeneral.programado_at: fecha_envio,
        models.NotificacionGeneral.imagen_url: datos.imagen_url,
        models.NotificacionGeneral.fecha_actividad: fecha_actividad,
        models.NotificacionGeneral.finaliza_at: finaliza_at
    }

    if es_actividad:
        cambios[models.NotificacionGeneral.destino] = (
            f"/actividad/{notificacion_id}"
        )
    else:
        cambios[models.NotificacionGeneral.destino] = datos.destino

    actualizadas = (
        db.query(models.NotificacionGeneral)
        .filter(
            models.NotificacionGeneral.id == notificacion_id,
            models.NotificacionGeneral.estado == "pendiente"
        )
        .update(cambios, synchronize_session=False)
    )

    db.commit()

    if actualizadas != 1:
        raise HTTPException(
            status_code=409,
            detail="La notificación ya no está pendiente y no puede modificarse."
        )

    return {
        "mensaje": "Notificación modificada correctamente."
    }