# app/main.py

import os
import shutil
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import FastAPI, Request, Depends
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from slowapi.errors import RateLimitExceeded
from slowapi import _rate_limit_exceeded_handler
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session


# Base de datos
from .db import Base, engine, SessionLocal, get_db

# Importar modelos para registrar todas las tablas
from app.models import *
from . import models

# Routers
from app.routers import (
    evangelizacion,
    misas,
    avisos,
    auth,
    frontend,
    donativos,
    noticias,
    reflexion_dominical,
    notificaciones,
    oraciones,
    grupos
)

from app.security import (
    exigir_administrador,
    generar_csrf_formulario
)
from app.routers.misas import obtener_liturgia

# =====================================
# CICLO DE VIDA - NOTIFICACIONES AUTOMÁTICAS
# =====================================

from app.notificaciones_programadas import (
    ejecutar_notificaciones_periodicamente
)


@asynccontextmanager
async def lifespan(app: FastAPI):
    tarea_notificaciones = asyncio.create_task(
        ejecutar_notificaciones_periodicamente()
    )

    try:
        yield
    finally:
        tarea_notificaciones.cancel()

        try:
            await tarea_notificaciones
        except asyncio.CancelledError:
            pass


# =====================================
# APLICACIÓN
# =====================================

app = FastAPI(
    title="ParroquiaApp",
    lifespan=lifespan
)

# =====================================
# PROTECCIÓN CONTRA SOLICITUDES ABUSIVAS
# =====================================

app.state.limiter = notificaciones.limiter
app.add_exception_handler(
    RateLimitExceeded,
    _rate_limit_exceeded_handler
)

# Crear tablas automáticamente
Base.metadata.create_all(bind=engine)

# Migración del campo es_permanente
from sqlalchemy import inspect, text

with engine.begin() as conn:
    columnas = inspect(conn).get_columns("noticias")

    if "es_permanente" not in [c["name"] for c in columnas]:
        conn.execute(text(
            "ALTER TABLE noticias ADD COLUMN es_permanente BOOLEAN NOT NULL DEFAULT 0"
        ))

# =====================================
# MIGRACIÓN: PROGRAMACIÓN DE ORACIONES
# =====================================

from sqlalchemy import inspect, text

with engine.begin() as conexion:
    columnas = {
        columna["name"]
        for columna in inspect(conexion).get_columns(
            "oraciones_diarias"
        )
    }

    if "programado_at" not in columnas:
        conexion.execute(text(
            "ALTER TABLE oraciones_diarias "
            "ADD COLUMN programado_at DATETIME"
        ))

    if "audio_url" not in columnas:
        conexion.execute(text(
            "ALTER TABLE oraciones_diarias "
            "ADD COLUMN audio_url VARCHAR(500)"
        ))

    conexion.execute(text(
        "CREATE INDEX IF NOT EXISTS "
        "ix_oraciones_diarias_programado_at "
        "ON oraciones_diarias (programado_at)"
    ))


# =====================================
# MIGRACIÓN: ACTIVIDADES PARROQUIALES
# =====================================

with engine.begin() as conexion:
    columnas = {
        columna["name"]
        for columna in inspect(conexion).get_columns(
            "notificaciones_generales"
        )
    }

    if "fecha_actividad" not in columnas:
        conexion.execute(text(
            "ALTER TABLE notificaciones_generales "
            "ADD COLUMN fecha_actividad DATE"
        ))

    if "finaliza_at" not in columnas:
        conexion.execute(text(
            "ALTER TABLE notificaciones_generales "
            "ADD COLUMN finaliza_at DATETIME"
        ))


# =====================================
# ROUTERS
# =====================================

app.include_router(evangelizacion.router)
app.include_router(misas.router)
app.include_router(avisos.router)
app.include_router(auth.router)
app.include_router(frontend.router)
app.include_router(noticias.router)
app.include_router(donativos.router)
app.include_router(reflexion_dominical.router)
app.include_router(notificaciones.router)
app.include_router(oraciones.router)
app.include_router(grupos.router)


# =====================================
# ARCHIVOS ESTÁTICOS
# =====================================

app.mount(
    "/static",
    StaticFiles(directory="app/static"),
    name="static"
)


# =====================================
# ARCHIVOS DE EVANGELIZACIÓN
# =====================================

IMAGENES_DIR = "/var/data/evangelizacion/imagenes"
AUDIOS_DIR = "/var/data/evangelizacion/audios"

os.makedirs(IMAGENES_DIR, exist_ok=True)
os.makedirs(AUDIOS_DIR, exist_ok=True)


# =====================================
# AUDIOS DE EVANGELIZACIÓN
# =====================================

app.mount(
    "/media/evangelizacion/audios",
    StaticFiles(directory=AUDIOS_DIR),
    name="media_evangelizacion_audios"
)


# =====================================
# IMÁGENES DE EVANGELIZACIÓN
# =====================================

app.mount(
    "/media/evangelizacion",
    StaticFiles(directory=IMAGENES_DIR),
    name="media_evangelizacion"
)


# =====================================
# IMÁGENES DE NOTICIAS
# =====================================

NOTICIAS_IMAGENES_DIR = "/var/data/noticias/imagenes"

# Crear carpeta persistente
os.makedirs(NOTICIAS_IMAGENES_DIR, exist_ok=True)

# Habilitar acceso público a las imágenes
app.mount(
    "/media/noticias",
    StaticFiles(directory=NOTICIAS_IMAGENES_DIR),
    name="media_noticias"
)

# =====================================
# IMÁGENES DE AVISOS
# =====================================

AVISOS_IMAGENES_DIR = "/var/data/avisos/imagenes"

# Crear carpeta persistente
os.makedirs(AVISOS_IMAGENES_DIR, exist_ok=True)

# Habilitar acceso público a las imágenes
app.mount(
    "/media/avisos",
    StaticFiles(directory=AVISOS_IMAGENES_DIR),
    name="media_avisos"
)

# =====================================
# IMÁGENES DE NOTIFICACIONES GENERALES
# =====================================

NOTIFICACIONES_IMAGENES_DIR = "/var/data/notificaciones/imagenes"

os.makedirs(NOTIFICACIONES_IMAGENES_DIR, exist_ok=True)

app.mount(
    "/media/notificaciones",
    StaticFiles(directory=NOTIFICACIONES_IMAGENES_DIR),
    name="media_notificaciones"
)

# =====================================
# AUDIOS DE REFLEXIONES DOMINICALES
# =====================================

REFLEXIONES_AUDIOS_DIR = "/var/data/reflexiones/audios"

os.makedirs(
    REFLEXIONES_AUDIOS_DIR,
    exist_ok=True
)

app.mount(
    "/media/reflexiones/audios",
    StaticFiles(directory=REFLEXIONES_AUDIOS_DIR),
    name="media_reflexiones_audios"
)

# =====================================
# IMÁGENES DE REFLEXIONES DOMINICALES
# =====================================

REFLEXIONES_IMAGENES_DIR = "/var/data/reflexiones/imagenes"

os.makedirs(
    REFLEXIONES_IMAGENES_DIR,
    exist_ok=True
)

app.mount(
    "/media/reflexiones",
    StaticFiles(directory=REFLEXIONES_IMAGENES_DIR),
    name="media_reflexiones"
)


# =====================================
# PLANTILLAS
# =====================================

templates = Jinja2Templates(
    directory="app/templates"
)


# =====================================
# PÁGINA PRINCIPAL
# =====================================

@app.get("/")
def root():
    return RedirectResponse(url="/app")



@app.get("/app", response_class=HTMLResponse)
def app_home(request: Request):
    db = SessionLocal()

    try:
        # =====================================
        # COLOR LITÚRGICO DEL DÍA
        # =====================================
        from zoneinfo import ZoneInfo

        ahora_canarias = datetime.now(
            ZoneInfo("Atlantic/Canary")
        )

        # La función litúrgica utiliza datetime sin zona horaria.
        fecha_liturgica = datetime(
            ahora_canarias.year,
            ahora_canarias.month,
            ahora_canarias.day
        )

        liturgia_hoy = obtener_liturgia(
            fecha_liturgica,
            db
        )

        colores_permitidos = {
            "verde": "#16803C",
            "morado": "#7E22CE",
            "violeta": "#7E22CE",
            "rojo": "#DC2626",
            "blanco": "#D4AF37",
            "rosa": "#DB2777"
        }

        nombre_color = (
            liturgia_hoy.get("color") or "verde"
        ).strip().lower()

        color_borde = colores_permitidos.get(
            nombre_color,
            "#D4AF37"
        )
        # =====================================
        # CONSULTAR NOTICIAS
        # =====================================
        noticias = (
            db.query(Noticia)
            .filter(Noticia.es_permanente == False)
            .order_by(
                Noticia.fecha.desc(),
                Noticia.id.desc()
            )
            .limit(6)
            .all()
        )

        # =====================================
        # CONSULTAR AVISOS PUBLICADOS
        # =====================================
        instante = datetime.now(timezone.utc).replace(tzinfo=None)

        avisos = (
            db.query(Aviso)
            .filter(
                (Aviso.programado_at.is_(None)) |
                (Aviso.programado_at <= instante)
            )
            .order_by(
                Aviso.publicado_at.desc(),
                Aviso.id.desc()
            )
            .limit(6)
            .all()
        )


        # =====================================
        # PUBLICACIONES PERMANENTES
        # =====================================
        permanentes = (
            db.query(Noticia)
            .filter(Noticia.es_permanente == True)
            .order_by(Noticia.id.asc())
            .limit(3)
            .all()
        )

        # =====================================
        # PREPARAR CARRUSEL
        # =====================================
        destacados = []

        for noticia in noticias:
            destacados.append({
                "tipo": "noticia",
                "titulo": noticia.titulo,
                "contenido": noticia.contenido,
                "fecha": noticia.fecha,
                "imagen": noticia.imagen,
                "url": "/noticias-publicas"
            })

        for aviso in avisos:
            destacados.append({
                "tipo": "aviso",
                "titulo": aviso.titulo,
                "contenido": aviso.cuerpo,
                "fecha": aviso.publicado_at,
                "imagen": None,
                "url": f"/aviso/{aviso.id}"
            })

        destacados.sort(
            key=lambda item: item["fecha"] or datetime.min,
            reverse=True
        )

        destacados = destacados[:6 - len(permanentes)]

        for publicacion in permanentes:
            destacados.append({
                "tipo": "permanente",
                "titulo": publicacion.titulo,
                "contenido": publicacion.contenido,
                "fecha": publicacion.fecha,
                "imagen": publicacion.imagen,
                "url": f"/publicacion-permanente/{publicacion.id}"
            })

        # =====================================
        # ACTIVIDADES PARROQUIALES VIGENTES
        # =====================================

        hoy_canarias = ahora_canarias.date()

        actividades_hoy = (
            db.query(NotificacionGeneral)
            .filter(
                NotificacionGeneral.fecha_actividad <= hoy_canarias,
                NotificacionGeneral.finaliza_at > instante,
                NotificacionGeneral.estado.in_(["pendiente", "enviada", "parcial"])
            )
            .order_by(
                NotificacionGeneral.fecha_actividad.asc(),
                NotificacionGeneral.id.asc()
            )
            .all()
        )

        # =====================================
        # MOSTRAR PANTALLA PRINCIPAL
        # =====================================
        return templates.TemplateResponse(
            "home_demo.html",
            {
                "request": request,
                "destacados": destacados,
                "actividades_hoy": actividades_hoy,
                "color_borde": color_borde,
                "color_liturgico": nombre_color,
                "celebracion_hoy": liturgia_hoy.get(
                    "celebracion", ""
                )
            }
        )

    finally:
        db.close()

# =====================================
# DETALLE PÚBLICO DE ACTIVIDAD
# =====================================

@app.get("/actividad/{actividad_id}", response_class=HTMLResponse)
def detalle_actividad(request: Request, actividad_id: int):

    from fastapi import HTTPException
    from zoneinfo import ZoneInfo

    with SessionLocal() as db:
        actividad = db.query(NotificacionGeneral).filter(
            NotificacionGeneral.id == actividad_id,
            NotificacionGeneral.fecha_actividad.isnot(None),
            NotificacionGeneral.finaliza_at.isnot(None)
        ).first()

        if actividad is None:
            raise HTTPException(
                status_code=404,
                detail="Actividad no encontrada."
            )

        ahora = datetime.now(timezone.utc).replace(tzinfo=None)

        if actividad.finaliza_at <= ahora:
            raise HTTPException(
                status_code=404,
                detail="Esta actividad ya ha finalizado."
            )

        fecha_actividad = actividad.fecha_actividad.strftime("%d/%m/%Y")

        finalizacion_canarias = actividad.finaliza_at.replace(
            tzinfo=timezone.utc
        ).astimezone(ZoneInfo("Atlantic/Canary"))

        hora_finalizacion = finalizacion_canarias.strftime(
            "%d/%m/%Y a las %H:%M"
        )

        return templates.TemplateResponse(
            "actividad_detalle.html",
            {
                "request": request,
                "actividad": actividad,
                "fecha_actividad": fecha_actividad,
                "hora_finalizacion": hora_finalizacion
            }
        )

# =====================================
# MENÚ PRINCIPAL DE LOS FELIGRESES
# =====================================

@app.get("/menu", response_class=HTMLResponse)
def menu_principal(request: Request):
    return templates.TemplateResponse(
        "menu_principal.html",
        {"request": request}
    )
    
# =====================================
# REFLEXIONES DOMINICALES PÚBLICAS
# =====================================

@app.get("/reflexiones-publicas", response_class=HTMLResponse)
def reflexiones_publicas(request: Request):
    return templates.TemplateResponse(
        "reflexiones_dominicales.html",
        {"request": request}
    )
    
# =====================================
# POLÍTICA DE PRIVACIDAD
# =====================================

@app.get("/politica-privacidad", response_class=HTMLResponse)
def mostrar_politica_privacidad(request: Request):
    return templates.TemplateResponse(
        "politica_privacidad.html",
        {"request": request}
    )
    



    
# =====================================
# ADMINISTRACIÓN DE REFLEXIONES DOMINICALES
# =====================================

@app.get("/admin/reflexiones", response_class=HTMLResponse)
def admin_reflexiones(
    request: Request,
    admin: bool = Depends(exigir_administrador)
):
    return templates.TemplateResponse(
        "admin_reflexiones.html",
        {"request": request}
    )


# =====================================
# COPIA DE SEGURIDAD
# =====================================

def backup_db():
    try:
        origen = "/var/data/parroquia.db"

        destino = (
            "/var/data/backup_"
            f"{datetime.now().strftime('%Y%m%d_%H%M%S')}.db"
        )

        if os.path.exists(origen):
            shutil.copy(origen, destino)
            print(f"Backup creado: {destino}")

    except Exception as e:
        print("Error backup:", e)


@app.on_event("shutdown")
def shutdown_event():
    backup_db()

# =====================================
# ADMINISTRACIÓN DE NOTIFICACIONES
# =====================================

@app.get("/admin/notificaciones", response_class=HTMLResponse)
def admin_notificaciones(
    request: Request,
    db: Session = Depends(get_db),
    admin: bool = Depends(exigir_administrador)
):
    csrf = generar_csrf_formulario(request)

    historial = (
        db.query(models.NotificacionGeneral)
        .order_by(models.NotificacionGeneral.id.desc())
        .limit(50)
        .all()
    )

    return templates.TemplateResponse(
        "admin_notificaciones.html",
        {
            "request": request,
            "csrf_token": csrf["csrf_token"],
            "csrf_firma": csrf["csrf_firma"],
            "historial": historial
        }
    )


# =====================================
# PANEL ADMINISTRADOR
# =====================================

@app.get("/admin", response_class=HTMLResponse)
def admin_panel(
    request: Request,
    admin: bool = Depends(exigir_administrador)
):
    return templates.TemplateResponse(
        "admin_panel.html",
        {"request": request}
    )


# =====================================
# ADMINISTRACIÓN DE AVISOS
# =====================================

@app.get("/admin/avisos", response_class=HTMLResponse)
def admin_avisos(request: Request):
    return templates.TemplateResponse(
        "admin_avisos.html",
        {"request": request}
    )


# =====================================
# AVISOS PÚBLICOS
# =====================================

@app.get("/avisos-publicos", response_class=HTMLResponse)
def avisos_publicos(request: Request):
    return templates.TemplateResponse(
        "avisos_publicos.html",
        {"request": request}
    )


@app.get("/aviso/{aviso_id}", response_class=HTMLResponse)
def vista_aviso(request: Request, aviso_id: int):
    return templates.TemplateResponse(
        "aviso_detalle.html",
        {
            "request": request,
            "aviso_id": aviso_id
        }
    )


# =====================================
# DETALLE DE PUBLICACIÓN PERMANENTE
# =====================================

@app.get("/publicacion-permanente/{publicacion_id}", response_class=HTMLResponse)
def vista_publicacion_permanente(request: Request, publicacion_id: int):

    with SessionLocal() as db:
        publicacion = (
            db.query(Noticia)
            .filter(
                Noticia.id == publicacion_id,
                Noticia.es_permanente == True
            )
            .first()
        )

        if publicacion is None:
            return HTMLResponse(
                "Publicación no encontrada.",
                status_code=404
            )

        return templates.TemplateResponse(
            "publicacion_permanente.html",
            {
                "request": request,
                "publicacion": publicacion
            }
        )

# =====================================
# NOTICIAS PÚBLICAS
# =====================================

@app.get("/noticias-publicas", response_class=HTMLResponse)
def noticias_publicas(request: Request):
    return templates.TemplateResponse(
        "noticias_publicas.html",
        {"request": request}
    )


# =====================================
# ADMINISTRACIÓN DE NOTICIAS
# =====================================

@app.get("/admin-noticias", response_class=HTMLResponse)
def admin_noticias(
    request: Request,
    admin: bool = Depends(exigir_administrador)
):
    return templates.TemplateResponse(
        "admin_noticias.html",
        {"request": request}
    )

# =====================================
# AUDIOS DE ORACIÓN DEL DÍA
# =====================================

ORACIONES_AUDIOS_DIR = "/var/data/oraciones/audios"

os.makedirs(
    ORACIONES_AUDIOS_DIR,
    exist_ok=True
)

app.mount(
    "/media/oraciones/audios",
    StaticFiles(directory=ORACIONES_AUDIOS_DIR),
    name="media_oraciones_audios"
)
    
# =====================================
# IMÁGENES DE ORACIÓN DEL DÍA
# =====================================

ORACIONES_IMAGENES_DIR = "/var/data/oraciones/imagenes"

os.makedirs(
    ORACIONES_IMAGENES_DIR,
    exist_ok=True
)

app.mount(
    "/media/oraciones",
    StaticFiles(directory=ORACIONES_IMAGENES_DIR),
    name="media_oraciones"
)

# =====================================
# IMÁGENES DE GRUPOS PARROQUIALES
# =====================================

GRUPOS_IMAGENES_DIR = "/var/data/grupos/imagenes"

os.makedirs(GRUPOS_IMAGENES_DIR, exist_ok=True)

app.mount(
    "/media/grupos",
    StaticFiles(directory=GRUPOS_IMAGENES_DIR),
    name="grupos_imagenes"
)



# =====================================
# PÁGINA PÚBLICA DE ORACIÓN DEL DÍA
# =====================================

@app.get("/oracion-del-dia", response_class=HTMLResponse)
def pagina_oracion_del_dia(request: Request):
    return templates.TemplateResponse(
        "oracion_del_dia.html",
        {"request": request}
    )


# =====================================
# PÁGINA PÚBLICA DEL HISTÓRICO DE ORACIONES
# =====================================

@app.get("/oraciones/historico-vista", response_class=HTMLResponse)
def pagina_historico_oraciones(request: Request):
    return templates.TemplateResponse(
        "oraciones_historico.html",
        {"request": request}
    )


# =====================================
# ADMINISTRACIÓN DE ORACIONES
# =====================================

@app.get("/admin/oraciones", response_class=HTMLResponse)
def administrar_oraciones(
    request: Request,
    admin: bool = Depends(exigir_administrador)
):
    return templates.TemplateResponse(
        "admin_oraciones.html",
        {"request": request}
    )


# =====================================
# ADMINISTRACIÓN DE GRUPOS PARROQUIALES
# =====================================

@app.get("/admin/grupos", response_class=HTMLResponse)
def administrar_grupos(
    request: Request,
    admin: bool = Depends(exigir_administrador)
):
    return templates.TemplateResponse(
        "admin_grupos.html",
        {"request": request}
    )



# =====================================
# GRUPOS PARROQUIALES PÚBLICOS
# =====================================

@app.get("/grupos", response_class=HTMLResponse)
def grupos_parroquiales(request: Request):
    return templates.TemplateResponse(
        "grupos.html",
        {"request": request}
    )


# =====================================
# FICHA INDIVIDUAL DE GRUPO PARROQUIAL
# =====================================

@app.get("/grupo/{grupo_id}", response_class=HTMLResponse)
def detalle_grupo_parroquial(
    request: Request,
    grupo_id: int
):
    return templates.TemplateResponse(
        "grupo_detalle.html",
        {"request": request}
    )