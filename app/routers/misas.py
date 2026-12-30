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
    """Liturgia del calendario romano en España, con fiestas parroquiales registradas."""
    def resultado(tiempo, color, celebracion):
        return {"tiempo": tiempo, "color": color, "celebracion": celebracion}

    fiesta = db.query(models.FiestaParroquia).filter(
        models.FiestaParroquia.fecha == fecha.date(),
        models.FiestaParroquia.parroquia_id == PARROQUIA_ID
    ).first()

    year = fecha.year
    dia = fecha.date()
    dia_semana = fecha.weekday()
    nombres_dias = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]
    pascua = calcular_pascua(year).date()
    ceniza = pascua - timedelta(days=46)
    ramos = pascua - timedelta(days=7)
    pentecostes = pascua + timedelta(days=49)
    navidad = datetime(year, 12, 25).date()
    adviento = navidad - timedelta(days=((navidad.weekday() + 1) % 7) + 21)
    epifania = datetime(year, 1, 6).date()
    bautismo = epifania + timedelta(days=1 if epifania.weekday() == 6 else (6 - epifania.weekday()) % 7)
    inicio_ordinario = bautismo + timedelta(days=1)

    # La misa vespertina del 24 de diciembre es la Vigilia de Navidad.
    if fecha.month == 12 and fecha.day == 24 and fecha.hour >= 18:
        return resultado("navidad", "blanco", "Vigilia de la Natividad del Señor")

    # Excepciones litúrgicas conocidas, anteriores a las fiestas locales cargadas.
    if dia == pascua:
        return resultado("pascua", "blanco", "Domingo de Pascua de la Resurrección del Señor")
    if dia == pascua - timedelta(days=2):
        return resultado("triduo", "rojo", "Viernes Santo de la Pasión del Señor")
    if dia == pascua - timedelta(days=3):
        return resultado("triduo", "blanco", "Jueves Santo de la Cena del Señor")
    if dia == ramos:
        return resultado("cuaresma", "rojo", "Domingo de Ramos en la Pasión del Señor")
    if dia == ceniza:
        return resultado("cuaresma", "morado", "Miércoles de Ceniza")
    if dia == pentecostes:
        return resultado("pascua", "rojo", "Domingo de Pentecostés")
    if dia == pascua + timedelta(days=42):
        return resultado("pascua", "blanco", "Ascensión del Señor")
    if dia == pentecostes + timedelta(days=7):
        return resultado("ordinario", "blanco", "Santísima Trinidad")
    if dia == pentecostes + timedelta(days=14):
        return resultado("ordinario", "blanco", "Santísimo Cuerpo y Sangre de Cristo")
    if dia == pentecostes + timedelta(days=19):
        return resultado("ordinario", "blanco", "Sagrado Corazón de Jesús")
    if dia == adviento - timedelta(days=7):
        return resultado("ordinario", "blanco", "Nuestro Señor Jesucristo, Rey del Universo")
    if dia == navidad:
        return resultado("navidad", "blanco", "Natividad del Señor")
    if fecha.month == 1 and fecha.day == 1:
        return resultado("navidad", "blanco", "Santa María, Madre de Dios")
    if fecha.month == 1 and fecha.day == 6:
        return resultado("navidad", "blanco", "Epifanía del Señor")
    if dia == bautismo:
        return resultado("navidad", "blanco", "Bautismo del Señor")
    if fecha.month == 12 and (26 <= fecha.day <= 31):
        sagrada_familia = (dia_semana == 6 or (fecha.day == 30 and navidad.weekday() == 6))
        if sagrada_familia:
            return resultado("navidad", "blanco", "Sagrada Familia de Jesús, María y José")
    if fecha.month == 12 and fecha.day == 8:
        return resultado("solemnidad", "celeste", fiesta.nombre if fiesta else "Inmaculada Concepción de la Virgen María")

    # Las celebraciones propias cargadas conservan su nombre y color.
    if fiesta:
        return resultado("calendario", fiesta.color, fiesta.nombre)

    if adviento <= dia < navidad:
        semana = ((dia - adviento).days // 7) + 1
        color = "rosa" if semana == 3 and dia_semana == 6 else "morado"
        if dia_semana == 6:
            nombre = f"{numero_romano(semana)} Domingo de Adviento"
        elif fecha.month == 12 and fecha.day >= 17:
            nombre = f"Feria de Adviento del {fecha.day} de diciembre"
        else:
            nombre = f"{nombres_dias[dia_semana]} de la {numero_romano(semana)} Semana de Adviento"
        return resultado("adviento", color, nombre)

    if fecha.month == 12 and fecha.day >= 26:
        color = "rojo" if fecha.day in (26, 28) else "blanco"
        return resultado("navidad", color, f"{nombres_dias[dia_semana]} de la Octava de Navidad")
    if fecha.month == 1 and dia < bautismo:
        if dia_semana == 6:
            return resultado("navidad", "blanco", "II Domingo después de Navidad")
        return resultado("navidad", "blanco", f"{nombres_dias[dia_semana]} del Tiempo de Navidad")

    if inicio_ordinario <= dia < ceniza:
        semana = 1 + (dia - inicio_ordinario).days // 7
        if dia_semana == 6:
            return resultado("ordinario", "verde", f"{numero_romano(semana + 1)} Domingo del Tiempo Ordinario")
        return resultado("ordinario", "verde", f"{nombres_dias[dia_semana]} de la {numero_romano(semana)} Semana del Tiempo Ordinario")

    if ceniza <= dia < pascua:
        if dia >= ramos:
            nombre = f"{nombres_dias[dia_semana]} Santo" if dia > ramos else "Domingo de Ramos"
            return resultado("semana_santa", "morado", nombre)
        primer_domingo = ceniza + timedelta(days=4)
        if dia < primer_domingo:
            return resultado("cuaresma", "morado", f"{nombres_dias[dia_semana]} después de Ceniza")
        semana = 1 + (dia - primer_domingo).days // 7
        color = "rosa" if semana == 4 and dia_semana == 6 else "morado"
        if dia_semana == 6:
            return resultado("cuaresma", color, f"{numero_romano(semana)} Domingo de Cuaresma")
        return resultado("cuaresma", color, f"{nombres_dias[dia_semana]} de la {numero_romano(semana)} Semana de Cuaresma")

    if pascua < dia < pentecostes:
        dias_pascua = (dia - pascua).days
        semana = dias_pascua // 7 + 1
        if dias_pascua <= 6:
            return resultado("pascua", "blanco", f"{nombres_dias[dia_semana]} de la Octava de Pascua")
        if dia_semana == 6:
            return resultado("pascua", "blanco", f"{numero_romano(semana)} Domingo de Pascua")
        return resultado("pascua", "blanco", f"{nombres_dias[dia_semana]} de la {numero_romano(semana)} Semana de Pascua")

    # El tramo posterior a Pentecostés se numera hacia atrás desde la semana XXXIV.
    if pentecostes < dia < adviento:
        ultimo_sabado = adviento - timedelta(days=1)
        semana = 34 - ((ultimo_sabado - dia).days // 7)
        if dia_semana == 6:
            return resultado("ordinario", "verde", f"{numero_romano(semana)} Domingo del Tiempo Ordinario")
        return resultado("ordinario", "verde", f"{nombres_dias[dia_semana]} de la {numero_romano(semana)} Semana del Tiempo Ordinario")

    return resultado("ordinario", "verde", f"{nombres_dias[dia_semana]} del Tiempo Ordinario")


# =========================
# 📋 LISTAR MISAS VIGENTES
# =========================
@router.get("/", response_model=list[schemas.MisaOut])
def listar_misas(db: Session = Depends(get_db)):

    from datetime import datetime, time
    from zoneinfo import ZoneInfo

    ahora = datetime.now(ZoneInfo("Atlantic/Canary"))
    inicio_hoy = datetime.combine(ahora.date(), time.min)

    misas = db.query(models.Misa)\
        .filter(
            models.Misa.parroquia_id == PARROQUIA_ID,
            models.Misa.fecha >= inicio_hoy
        )\
        .order_by(models.Misa.fecha.asc())\
        .all()

    for misa in misas:

        fecha_liturgica = misa.fecha
        
        # Misa vespertina de Santa María, Madre de Dios
        if (
            misa.fecha.month == 12
            and misa.fecha.day == 31
            and misa.fecha.hour >= 18
        ):
            fecha_liturgica = misa.fecha + timedelta(days=1)

        # Liturgia del domingo para las misas de víspera
        if misa.fecha.weekday() == 5 and misa.fecha.hour >= 19:
            fecha_liturgica = misa.fecha + timedelta(days=1)

        lit = obtener_liturgia(fecha_liturgica, db)

        # Conservar el color y la celebración litúrgica
        misa.color = lit.get("color", "blanco")
        celebracion = lit.get("celebracion", "")

        # Mensaje parroquial independiente
        misa.mensaje_votivo = ""

        if not misa.ocultar_mensaje_votivo:

            dia_semana = misa.fecha.weekday()

            if dia_semana == 2:
                misa.mensaje_votivo = "Misa votiva de San José"

            elif dia_semana == 4 and 1 <= misa.fecha.day <= 7:
                misa.mensaje_votivo = (
                    "Misa votiva del Sagrado Corazón de Jesús"
                )

        # Mantener intacta la descripción original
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

    # Guardar la excepción del mensaje votivo
    if datos.ocultar_mensaje_votivo is not None:
        misa.ocultar_mensaje_votivo = datos.ocultar_mensaje_votivo
    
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