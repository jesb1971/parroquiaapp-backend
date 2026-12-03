
"""Rutas del módulo de Avisos."""

from datetime import datetime, timezone
from zoneinfo import ZoneInfo
from pathlib import Path
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, UploadFile, File
from sqlalchemy.orm import Session
from sqlalchemy import or_

from ..db import get_db
from .. import models, schemas
from app.security import exigir_administrador

# =====================================
# ALMACENAMIENTO DE IMÁGENES DE AVISOS
# =====================================

IMAGENES_DIR = Path("/var/data/avisos/imagenes")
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
# GUARDAR IMAGEN DE AVISO
# =====================================

async def guardar_imagen_aviso(imagen: UploadFile):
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

    return ruta, f"/media/avisos/{nombre}"

router = APIRouter(
    prefix="/avisos",
    tags=["avisos"]
)


# =====================================
# CONVERTIR HORA DE CANARIAS A UTC
# =====================================

def convertir_canarias_utc(fecha_programada):
    if fecha_programada is None:
        return None

    if fecha_programada.tzinfo is None:
        fecha_programada = fecha_programada.replace(
            tzinfo=ZoneInfo("Atlantic/Canary")
        )

    return fecha_programada.astimezone(
        timezone.utc
    ).replace(tzinfo=None)


def ahora_utc():
    return datetime.now(timezone.utc).replace(tzinfo=None)
    
# =====================================
# SUBIR IMAGEN DE AVISO
# =====================================

@router.post("/subir-imagen")
async def subir_imagen_aviso(
    imagen: UploadFile = File(...),
    admin: bool = Depends(exigir_administrador)
):
    ruta_guardada, imagen_url = await guardar_imagen_aviso(imagen)

    return {
        "imagen_url": imagen_url
    }

# =====================================
# LISTAR AVISOS PUBLICADOS
# =====================================

@router.get("/", response_model=list[schemas.AvisoOut])
def listar_avisos(db: Session = Depends(get_db)):
    """Devuelve únicamente los avisos ya publicados."""

    instante = ahora_utc()

    return (
        db.query(models.Aviso)
        .filter(
            or_(
                models.Aviso.programado_at.is_(None),
                models.Aviso.programado_at <= instante
            )
        )
        .order_by(
            models.Aviso.publicado_at.desc(),
            models.Aviso.id.desc()
        )
        .all()
    )


# =====================================
# LISTAR TODOS LOS AVISOS (ADMIN)
# =====================================

@router.get("/admin/todos", response_model=list[schemas.AvisoOut])
def listar_avisos_admin(
    db: Session = Depends(get_db),
    admin: bool = Depends(exigir_administrador)
):
    """Incluye avisos publicados y programados."""

    return (
        db.query(models.Aviso)
        .order_by(
            models.Aviso.publicado_at.desc(),
            models.Aviso.id.desc()
        )
        .all()
    )


# =====================================
# CREAR AVISO DE PRUEBA
# =====================================

@router.post("/crear", response_model=schemas.AvisoOut)
def crear_aviso_demo(
    db: Session = Depends(get_db),
    admin: bool = Depends(exigir_administrador)
):
    aviso = models.Aviso(
        titulo="Aviso de ejemplo",
        cuerpo="Este es un aviso de prueba creado automáticamente.",
        publicado_at=ahora_utc(),
        programado_at=None,
        parroquia_id=None,
    )

    db.add(aviso)
    db.commit()
    db.refresh(aviso)

    return aviso


# =====================================
# CREAR AVISO
# =====================================


@router.post("/", response_model=schemas.AvisoOut)
def crear_aviso(
    aviso: schemas.AvisoCreate,
    db: Session = Depends(get_db),
    admin: bool = Depends(exigir_administrador)
):
    instante = ahora_utc()
    programado = convertir_canarias_utc(aviso.programado_at)

    if programado is not None and programado <= instante:
        raise HTTPException(
            status_code=400,
            detail="La fecha programada debe ser futura."
        )

    nuevo_aviso = models.Aviso(
        titulo=aviso.titulo,
        cuerpo=aviso.cuerpo,
        publicado_at=programado if programado is not None else instante,
        programado_at=programado,
        parroquia_id=aviso.parroquia_id,
        imagen_url=aviso.imagen_url,
    )

    try:
        db.add(nuevo_aviso)

        # Obtener el ID antes de registrar la notificación
        db.flush()

        # Registrar notificación automática si está programado
        if programado is not None:
            notificacion = models.NotificacionAviso(
                aviso_id=nuevo_aviso.id,
                programado_at=programado,
                estado="pendiente"
            )

            db.add(notificacion)

        # Guardar ambas operaciones en una sola transacción
        db.commit()
        db.refresh(nuevo_aviso)

    except Exception:
        db.rollback()
        raise

    return nuevo_aviso


# =====================================
# ACTUALIZAR AVISO
# =====================================


@router.put("/{aviso_id}", response_model=schemas.AvisoOut)
def actualizar_aviso(
    aviso_id: int,
    datos: schemas.AvisoCreate,
    db: Session = Depends(get_db),
    admin: bool = Depends(exigir_administrador)
):
    aviso = db.get(models.Aviso, aviso_id)

    if aviso is None:
        raise HTTPException(
            status_code=404,
            detail="Aviso no encontrado"
        )

    instante = ahora_utc()
    if (
        aviso.programado_at is not None
        and datos.programado_at is not None
        and datos.programado_at.tzinfo is None
        and datos.programado_at == aviso.programado_at
        ):
        nueva_programacion = aviso.programado_at
    else:
        nueva_programacion = convertir_canarias_utc(datos.programado_at)

    ya_publicado = (
        aviso.programado_at is None
        or aviso.programado_at <= instante
    )

    notificacion = (
        db.query(models.NotificacionAviso)
        .filter(models.NotificacionAviso.aviso_id == aviso.id)
        .first()
    )

    # No permitir reprogramar avisos publicados
    
    if (
        ya_publicado
        and nueva_programacion is not None
        and nueva_programacion != aviso.programado_at
    ):
        raise HTTPException(
            status_code=400,
            detail="Un aviso publicado no puede volver a programarse."
        )


    # Validar fechas futuras
    if (
        not ya_publicado
        and nueva_programacion is not None
        and nueva_programacion <= instante
    ):
        raise HTTPException(
            status_code=400,
            detail="La fecha programada debe ser futura."
        )

    # No modificar una programación que ya está procesándose
    if (
        not ya_publicado
        and notificacion is not None
        and notificacion.estado != "pendiente"
    ):
        raise HTTPException(
            status_code=400,
            detail="No se puede modificar una programación ya procesada."
        )

    aviso.titulo = datos.titulo
    aviso.cuerpo = datos.cuerpo
    aviso.imagen_url = datos.imagen_url

    if not ya_publicado:

        aviso.programado_at = nueva_programacion

        aviso.publicado_at = (
            nueva_programacion
            if nueva_programacion is not None
            else instante
        )

        if nueva_programacion is None:
            # Publicación inmediata: cancelar envío pendiente
            if (
                notificacion is not None
                and notificacion.estado == "pendiente"
            ):
                db.delete(notificacion)

        elif notificacion is not None:
            # Actualizar fecha de envío pendiente
            if notificacion.estado == "pendiente":
                notificacion.programado_at = nueva_programacion

        else:
            # Crear registro si todavía no existe
            db.add(
                models.NotificacionAviso(
                    aviso_id=aviso.id,
                    programado_at=nueva_programacion,
                    estado="pendiente"
                )
            )

    try:
        db.commit()
        db.refresh(aviso)

    except Exception:
        db.rollback()
        raise

    return aviso

# =====================================
# ELIMINAR AVISO
# =====================================


@router.delete("/{aviso_id}")
def eliminar_aviso(
    aviso_id: int,
    db: Session = Depends(get_db),
    admin: bool = Depends(exigir_administrador)
):
    aviso = (
        db.query(models.Aviso)
        .filter(models.Aviso.id == aviso_id)
        .first()
    )

    if not aviso:
        return {"error": "Aviso no encontrado"}

    notificacion = (
        db.query(models.NotificacionAviso)
        .filter(models.NotificacionAviso.aviso_id == aviso.id)
        .first()
    )

    # Evitar eliminar un aviso mientras su
    # notificación se está enviando.
    if (
        notificacion is not None
        and notificacion.estado == "procesando"
    ):
        raise HTTPException(
            status_code=409,
            detail=(
                "No se puede eliminar el aviso mientras "
                "se está procesando su notificación."
            )
        )

    try:
        # Eliminar primero la notificación asociada
        if notificacion is not None:
            db.delete(notificacion)

        # Eliminar el aviso
        db.delete(aviso)

        # Confirmar ambas operaciones conjuntamente
        db.commit()

    except Exception:
        db.rollback()
        raise

    return {"mensaje": "Aviso eliminado"}



# =====================================
# CONSULTAR AVISO INDIVIDUAL
# =====================================

@router.get("/{aviso_id}", response_model=schemas.AvisoOut)
def obtener_aviso(
    aviso_id: int,
    db: Session = Depends(get_db)
):
    aviso = db.get(models.Aviso, aviso_id)

    if aviso is None:
        raise HTTPException(
            status_code=404,
            detail="Aviso no encontrado"
        )

    if (
        aviso.programado_at is not None
        and aviso.programado_at > ahora_utc()
    ):
        raise HTTPException(
            status_code=404,
            detail="Aviso no encontrado"
        )

    return aviso
