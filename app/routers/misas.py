"""Rutas de misas (definitivas)."""

from fastapi import APIRouter, Depends, HTTPException, Query, UploadFile, File
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
import csv
from io import StringIO

from ..db import get_db
from .. import models, schemas
from app.security import exigir_administrador
from ..services.misas_scheduler import generar_misas

router = APIRouter(prefix="/misas", tags=["misas"])
PARROQUIA_ID = 1


# =========================
# 🔢 NÚMEROS ROMANOS
# =========================
def numero_romano(n):
    romanos = {
        1:"I",2:"II",3:"III",4:"IV",5:"V",6:"VI",7:"VII",8:"VIII",9:"IX",10:"X",
        11:"XI",12:"XII",13:"XIII",14:"XIV",15:"XV",16:"XVI",17:"XVII",18:"XVIII",
        19:"XIX",20:"XX",21:"XXI",22:"XXII",23:"XXIII",24:"XXIV",25:"XXV",
        26:"XXVI",27:"XXVII",28:"XXVIII",29:"XXIX",30:"XXX",31:"XXXI",
        32:"XXXII",33:"XXXIII",34:"XXXIV"
    }
    return romanos.get(n, str(n))


# =========================
# 📅 PASCUA
# =========================
def calcular_pascua(year):
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19*a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2*e + 2*i - h - k) % 7
    m = (a + 11*h + 22*l) // 451
    month = (h + l - 7*m + 114) // 31
    day = ((h + l - 7*m + 114) % 31) + 1
    return datetime(year, month, day)


# =========================
# 📂 CARGAR CSV
# =========================
@router.post("/cargar-calendario")
def cargar_calendario(
    file: UploadFile = File(...),
    db: Session = Depends(get_db),
    admin: bool = Depends(exigir_administrador)
):

    contenido = file.file.read().decode("utf-8")
    reader = csv.reader(StringIO(contenido), delimiter=';')

    next(reader, None)

    db.query(models.FiestaParroquia).delete()

    for row in reader:
        try:
            fecha = datetime.strptime(row[0].strip(), "%Y-%m-%d").date()
            nombre = row[1].strip()
            color = row[2].strip()

            db.add(models.FiestaParroquia(
                parroquia_id=PARROQUIA_ID,
                fecha=fecha,
                nombre=nombre,
                color=color
            ))
        except:
            pass

    db.commit()
    return {"ok": "Calendario cargado"}


# =========================
# 🧠 LITURGIA
# =========================
def obtener_liturgia(fecha: datetime, db: Session):

    fiesta = db.query(models.FiestaParroquia).filter(
        models.FiestaParroquia.fecha == fecha.date(),
        models.FiestaParroquia.parroquia_id == PARROQUIA_ID
    ).first()

    # Color especial de la Inmaculada Concepción en España
    if fecha.month == 12 and fecha.day == 8:
        return {
            "tiempo": "solemnidad",
            "color": "celeste",
            "celebracion": fiesta.nombre if fiesta else "Inmaculada Concepción de la Virgen María"
        }

    if fiesta:
        return {
            "tiempo": "calendario",
            "color": fiesta.color,
            "celebracion": fiesta.nombre
        }

    year = fecha.year
    pascua = calcular_pascua(year)

    nombres_dias = [
        "Lunes", "Martes", "Miércoles",
        "Jueves", "Viernes", "Sábado", "Domingo"
    ]

    dia_semana = fecha.weekday()

    # =========================
    # FECHAS LITÚRGICAS
    # =========================
    miercoles_ceniza = pascua - timedelta(days=46)
    pentecostes = pascua + timedelta(days=49)
    inicio_ordinario_post = pentecostes + timedelta(days=1)

    # Cuarto domingo anterior a Navidad
    navidad = datetime(year, 12, 25)
    domingo_anterior_navidad = navidad - timedelta(
        days=(navidad.weekday() + 1) % 7
    )

    primer_domingo_adviento = domingo_anterior_navidad - timedelta(days=21)

    # =========================
    # ADVIENTO
    # =========================
    if primer_domingo_adviento <= fecha < navidad:

        dias_adviento = (fecha.date() - primer_domingo_adviento.date()).days
        semana = (dias_adviento // 7) + 1

        semana_romana = numero_romano(semana)

        # III Domingo de Adviento: Gaudete
        color = "morado"

        if semana == 3 and dia_semana == 6:
            color = "rosa"

        if dia_semana == 6:
            celebracion = f"{semana_romana} Domingo de Adviento"
        else:
            celebracion = (
                f"{nombres_dias[dia_semana]} "
                f"de la {semana_romana} Semana de Adviento"
            )

        # Del 17 al 24 de diciembre
        if fecha.month == 12 and fecha.day >= 17:
            if dia_semana != 6:
                celebracion = f"Feria de Adviento del {fecha.day} de diciembre"

        return {
            "tiempo": "adviento",
            "color": color,
            "celebracion": celebracion
        }

    # =========================
    # NAVIDAD
    # =========================
    if fecha.month == 12 and fecha.day >= 25:

        if fecha.day == 25:
            celebracion = "Natividad del Señor"
        else:
            celebracion = (
                f"{nombres_dias[dia_semana]} "
                "de la Octava de Navidad"
            )

        return {
            "tiempo": "navidad",
            "color": "blanco",
            "celebracion": celebracion
        }

    # =========================
    # CUARESMA
    # =========================
    if miercoles_ceniza <= fecha < pascua:
        return {
            "tiempo": "cuaresma",
            "color": "morado",
            "celebracion": f"{nombres_dias[dia_semana]} de Cuaresma"
        }

    dias = (fecha - pascua).days

    # =========================
    # PASCUA
    # =========================
    if dias == 0:
        return {
            "tiempo": "pascua",
            "color": "blanco",
            "celebracion": "Domingo de Pascua"
        }

    if 1 <= dias <= 6:
        nombres = [
            "Lunes de la Octava de Pascua",
            "Martes de la Octava de Pascua",
            "Miércoles de la Octava de Pascua",
            "Jueves de la Octava de Pascua",
            "Viernes de la Octava de Pascua",
            "Sábado de la Octava de Pascua",
        ]

        return {
            "tiempo": "pascua",
            "color": "blanco",
            "celebracion": nombres[dias - 1]
        }

    domingos = {
        7: "II Domingo de Pascua",
        14: "III Domingo de Pascua",
        21: "IV Domingo de Pascua",
        28: "V Domingo de Pascua",
        35: "VI Domingo de Pascua",
        42: "VII Domingo de Pascua",
        49: "Domingo de Pentecostés"
    }

    if dia_semana == 6 and dias in domingos:
        return {
            "tiempo": "pascua",
            "color": "blanco",
            "celebracion": domingos[dias]
        }

    if 0 < dias <= 49:
        semana = ((dias - 7) // 7) + 2

        return {
            "tiempo": "pascua",
            "color": "blanco",
            "celebracion": (
                f"{nombres_dias[dia_semana]} "
                f"de la {numero_romano(semana)} Semana de Pascua"
            )
        }

    # =========================
    # TIEMPO ORDINARIO
    # =========================
    dias_post = (fecha - inicio_ordinario_post).days
    semana = 8 + (dias_post // 7)

    if dia_semana == 6:
        semana += 1

    return {
        "tiempo": "ordinario",
        "color": "verde",
        "celebracion": (
            f"{nombres_dias[dia_semana]} "
            f"de la {numero_romano(semana)} "
            "Semana del Tiempo Ordinario"
        )
    }

# =========================
# 📋 LISTAR MISAS VIGENTES
# =========================
@router.get("/", response_model=list[schemas.MisaOut])
def listar_misas(db: Session = Depends(get_db)):

    from datetime import datetime, time
    from zoneinfo import ZoneInfo

    # Fecha actual en Canarias
    ahora = datetime.now(ZoneInfo("Atlantic/Canary"))

    inicio_hoy = datetime.combine(
        ahora.date(),
        time.min
    )

    misas = db.query(models.Misa)\
        .filter(
            models.Misa.parroquia_id == PARROQUIA_ID,
            models.Misa.fecha >= inicio_hoy
        )\
        .order_by(models.Misa.fecha.asc())\
        .all()

    for misa in misas:

        fecha_liturgica = misa.fecha

        # Misas vespertinas del sábado
        if misa.fecha.weekday() == 5 and misa.fecha.hour >= 19:
            fecha_liturgica = misa.fecha + timedelta(days=1)

        lit = obtener_liturgia(fecha_liturgica, db)

        # Conservar el color litúrgico original
        misa.color = lit.get("color", "blanco")
        celebracion = lit.get("celebracion", "")

        # Consultar celebraciones registradas
        fiesta = db.query(models.FiestaParroquia).filter(
            models.FiestaParroquia.fecha == misa.fecha.date(),
            models.FiestaParroquia.parroquia_id == PARROQUIA_ID
        ).first()

        dia_semana = misa.fecha.weekday()
        primer_viernes = (
            dia_semana == 4
            and 1 <= misa.fecha.day <= 7
        )

        tiempo = lit.get("tiempo")

        # Aplicar las indicaciones del sacerdote
        # sin sustituir celebraciones registradas
        # ni descripciones editadas manualmente.
        if not misa.es_manual and fiesta is None:

            # Miércoles: San José, en Tiempo Ordinario
            if dia_semana == 2 and tiempo == "ordinario":
                celebracion = "Misa votiva de San José"

            # Primer viernes: Sagrado Corazón
            elif primer_viernes and (
                tiempo == "ordinario"
                or (
                    tiempo == "adviento"
                    and misa.fecha.day < 17
                )
            ):
                celebracion = (
                    "Misa votiva del Sagrado Corazón de Jesús"
                )

        # Mostrar la descripción sin modificarla en BD
        if celebracion:
            if misa.descripcion and misa.descripcion.strip():
                if celebracion not in misa.descripcion:
                    misa.descripcion_final = (
                        f"{misa.descripcion} | {celebracion}"
                    )
                else:
                    misa.descripcion_final = misa.descripcion
            else:
                misa.descripcion_final = celebracion
        else:
            misa.descripcion_final = misa.descripcion or ""

    return misas

    
# =========================
# 🔄 REGENERAR
# =========================
@router.post("/regenerar")
def regenerar(
    meses: int = Query(3),
    db: Session = Depends(get_db),
    admin: bool = Depends(exigir_administrador)
):

    db.query(models.Misa).delete()
    db.commit()

    generar_misas(db, semanas=meses * 4, parroquia_id=PARROQUIA_ID)

    return {"ok": "Regenerado"}


# =========================
# ✏️ EDITAR
# =========================
@router.put("/{misa_id}")
def editar_misa(
    misa_id: int,
    datos: schemas.MisaUpdate,
    db: Session = Depends(get_db),
    admin: bool = Depends(exigir_administrador)
):

    misa = db.query(models.Misa).filter(models.Misa.id == misa_id).first()

    if not misa:
        raise HTTPException(status_code=404, detail="Misa no encontrada")

    # 🔹 Si cambia fecha
    if datos.fecha:
        misa.fecha = datos.fecha

    # 🔥 CLAVE: si el usuario escribe → marcar como manual
    if datos.descripcion is not None:
        misa.descripcion = datos.descripcion
        misa.es_manual = True

    db.commit()
    db.refresh(misa)

    return {"ok": "Misa actualizada"}

# =========================
# ❌ ELIMINAR
# =========================
@router.delete("/{misa_id}")
def eliminar_misa(
    misa_id: int,
    db: Session = Depends(get_db),
    admin: bool = Depends(exigir_administrador)
):

    misa = db.query(models.Misa).filter(models.Misa.id == misa_id).first()

    if not misa:
        raise HTTPException(404, "No encontrada")

    db.delete(misa)
    db.commit()

    return {"ok": "Eliminada"}

# =========================
# ➕ CREAR MISA (BACKEND)
# =========================
@router.post("")
def crear_misa(datos: schemas.MisaCreate, db: Session = Depends(get_db)):

    nueva_misa = models.Misa(
        fecha=datos.fecha,
        descripcion=datos.descripcion if datos.descripcion else "",
        parroquia_id=PARROQUIA_ID
    )

    db.add(nueva_misa)
    db.commit()
    db.refresh(nueva_misa)

    return {"ok": "Misa creada"}