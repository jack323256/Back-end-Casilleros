# sorteo_routes.py
import csv
import io
import random
import traceback
from datetime import datetime
from flask import request
from flask_restx import Namespace, Resource
from .models import Assignment, ExcepcionCasillero
from . import db

sorteo_bp = Namespace('sorteo', description='Sorteo aleatorio y excepciones de casilleros')

DURACION_POR_MOTIVO = {
    'Alto Rendimiento Académico': 1,        # 1 por grupo (1 cuatrimestre, exento de mantenimiento)
    'Chico/Chica UTXJ': 3,                  # 1 año completo (3 cuatrimestres)
    'Mejor Aprovechamiento Académico': 1,   # 1 cuatrimestre
    'Cumplimiento de Servicio': 1           # 1 cuatrimestre
}


def abreviar_carrera(carrera):
    c = (carrera or '').lower()
    if 'ingenier' in c:
        return 'IMI'
    if 'petrolero' in c:
        return 'MP'
    if 'soldadura' in c:
        return 'MS'
    if 'industrial' in c:
        return 'MI'
    return (carrera or 'MI').strip().upper()


def parsear_csv_alumnos(file_storage):
    """
    Lee el CSV de alumnos (incluyendo reportes con encabezados institucionales
    como Reporte_Congreso.csv), extrae solo Matricula, Nombre Completo, Carrera,
    Grado y Grupo, avanza +1 el grado y separa automáticamente a quienes pasan
    o están en estadía (6° y 11° / 10°).
    """
    raw_bytes = file_storage.read()
    try:
        contenido = raw_bytes.decode('utf-8-sig')
    except UnicodeDecodeError:
        contenido = raw_bytes.decode('latin-1')

    lineas = contenido.splitlines()
    indice_header = None
    for idx, linea in enumerate(lineas):
        if 'Matricula' in linea and 'Nombre Completo' in linea:
            indice_header = idx
            break

    if indice_header is None:
        raise ValueError(
            'No se encontraron las columnas "Matricula" y "Nombre Completo" en el archivo CSV.'
        )

    csv_limpio = '\n'.join(lineas[indice_header:])
    reader = csv.DictReader(io.StringIO(csv_limpio))

    elegibles = []
    excluidos_estadia = []
    matriculas_vistas = set()

    for fila in reader:
        matricula = str(fila.get('Matricula', '')).strip()
        nombre = str(fila.get('Nombre Completo', '')).strip()
        carrera = str(fila.get('Carrera', '')).strip()
        grado_raw = str(fila.get('Grado', '')).strip()
        grupo = str(fila.get('Grupo', '')).strip().upper()[:1] or 'A'

        if not matricula or not nombre or matricula in matriculas_vistas:
            continue

        try:
            grado = int(float(grado_raw))
        except ValueError:
            continue

        matriculas_vistas.add(matricula)
        grado_siguiente = min(grado + 1, 11)

        registro = {
            'matricula': matricula,
            'alumno': nombre,
            'carrera': carrera,
            'cuatrimestre': grado_siguiente,
            'grupo': grupo
        }

        # Regla: 5° (pasa a 6° Estadía), 6°, 10° (pasa a 11° Estadía) y 11° no participan
        if grado in (5, 6, 10, 11) or grado_siguiente in (6, 11):
            excluidos_estadia.append(registro)
        else:
            elegibles.append(registro)

    return elegibles, excluidos_estadia


@sorteo_bp.route('/excepciones')
class ExcepcionesList(Resource):
    def get(self):
        excepciones = ExcepcionCasillero.query.order_by(ExcepcionCasillero.id.desc()).all()
        return [e.to_dict() for e in excepciones], 200

    def post(self):
        try:
            data = request.get_json() or {}
            matricula = str(data.get('matricula', '')).strip()
            alumno = str(data.get('alumno', '')).strip()
            motivo = str(data.get('motivo', '')).strip()
            casillero_fijo = data.get('numero_casillero_fijo')

            if not matricula or not alumno or not motivo:
                return {'message': 'Matrícula, alumno y motivo son obligatorios.'}, 400

            cuatrimestres = DURACION_POR_MOTIVO.get(motivo, 1)

            # Si no se especificó casillero, buscamos si el alumno ya tiene uno asignado
            if not casillero_fijo:
                asignacion_actual = Assignment.query.filter_by(matricula=matricula).first()
                if asignacion_actual:
                    casillero_fijo = asignacion_actual.numero_casillero
            else:
                casillero_fijo = int(casillero_fijo)

            existente = ExcepcionCasillero.query.filter_by(matricula=matricula).first()
            if existente:
                existente.alumno = alumno
                existente.motivo = motivo
                existente.cuatrimestres_restantes = cuatrimestres
                existente.numero_casillero_fijo = casillero_fijo
                existente.activa = True
                db.session.commit()
                return existente.to_dict(), 200

            nueva = ExcepcionCasillero(
                matricula=matricula,
                alumno=alumno,
                motivo=motivo,
                cuatrimestres_restantes=cuatrimestres,
                numero_casillero_fijo=casillero_fijo,
                activa=True
            )
            db.session.add(nueva)
            db.session.commit()
            return nueva.to_dict(), 201

        except Exception as e:
            db.session.rollback()
            traceback.print_exc()
            return {'message': f'Error al guardar excepción: {str(e)}'}, 500


@sorteo_bp.route('/excepciones/<int:id>')
class ExcepcionResource(Resource):
    def delete(self, id):
        exc = ExcepcionCasillero.query.get_or_404(id)
        db.session.delete(exc)
        db.session.commit()
        return '', 204


@sorteo_bp.route('/cargar-csv')
class CargarCSV(Resource):
    def post(self):
        try:
            if 'file' not in request.files:
                return {'message': 'Debes subir un archivo .csv'}, 400

            file = request.files['file']
            if not file.filename.lower().endswith('.csv'):
                return {'message': 'El archivo debe tener extensión .csv'}, 400

            elegibles, excluidos = parsear_csv_alumnos(file)
            return {
                'elegibles': elegibles,
                'excluidos_estadia': excluidos,
                'resumen': {
                    'total_leidos': len(elegibles) + len(excluidos),
                    'total_elegibles': len(elegibles),
                    'total_excluidos_decimo': len(excluidos)
                }
            }, 200

        except Exception as e:
            traceback.print_exc()
            return {'message': f'Error al procesar CSV: {str(e)}'}, 400


@sorteo_bp.route('/simular')
class SimularSorteo(Resource):
    def post(self):
        try:
            data = request.get_json() or {}
            participantes = data.get('participantes', [])
            matriculas_baja = {
                str(m).strip() for m in data.get('matriculas_baja', []) if str(m).strip()
            }
            total_casilleros = int(data.get('total_casilleros', 170))
            lugares_apartados = int(data.get('lugares_apartados', 20))
            periodo = data.get('periodo', '').strip()

            if not participantes:
                return {'message': 'No hay participantes cargados para el sorteo.'}, 400

            csv_por_matricula = {
                str(p['matricula']).strip(): p for p in participantes
            }
            asignaciones_actuales = {
                a.matricula: a for a in Assignment.query.all()
            }

            excepciones_activas = ExcepcionCasillero.query.filter(
                ExcepcionCasillero.activa.is_(True),
                ExcepcionCasillero.cuatrimestres_restantes > 0
            ).all()

            # Casilleros reservados para asignación manual / Alto Rendimiento (#1 al #lugares_apartados)
            casilleros_reservados = set(range(1, min(lugares_apartados, total_casilleros) + 1))
            casilleros_disponibles = set(range(1, total_casilleros + 1))

            asignaciones_directas = []
            matriculas_exentas = set()
            excepciones_sin_casillero = []

            # 1. Procesar excepciones activas (Alto Rendimiento, Chico/Chica UTXJ, etc.)
            for exc in excepciones_activas:
                matriculas_exentas.add(exc.matricula)
                datos_csv = csv_por_matricula.get(exc.matricula)
                datos_actuales = asignaciones_actuales.get(exc.matricula)

                casillero = exc.numero_casillero_fijo
                if not casillero and datos_actuales:
                    casillero = datos_actuales.numero_casillero

                item_base = {
                    'excepcion_id': exc.id,
                    'matricula': exc.matricula,
                    'alumno': datos_csv['alumno'] if datos_csv else exc.alumno,
                    'carrera': datos_csv['carrera'] if datos_csv else 'Mantenimiento',
                    'cuatrimestre': datos_csv['cuatrimestre'] if datos_csv else (datos_actuales.cuatrimestre if datos_actuales else 1),
                    'grupo': datos_csv['grupo'] if datos_csv else (datos_actuales.grupo if datos_actuales else 'A'),
                    'tipo': 'Excepción',
                    'motivo': exc.motivo,
                    'cuatrimestres_restantes': exc.cuatrimestres_restantes,
                    'periodo': periodo
                }

                if casillero and casillero in casilleros_disponibles:
                    casilleros_disponibles.remove(casillero)
                    casilleros_reservados.discard(casillero)
                    item_base['numero_casillero'] = casillero
                    asignaciones_directas.append(item_base)
                else:
                    excepciones_sin_casillero.append(item_base)

            # Excepciones sin número fijo toman primero de los reservados
            reservados_libres = sorted(casilleros_reservados)
            for item in excepciones_sin_casillero:
                if reservados_libres:
                    num = reservados_libres.pop(0)
                    casilleros_reservados.discard(num)
                    casilleros_disponibles.discard(num)
                    item['numero_casillero'] = num
                    asignaciones_directas.append(item)

            # Quitar los casilleros reservados restantes del pool del sorteo aleatorio
            pool_sorteo = list(casilleros_disponibles - casilleros_reservados)
            rng = random.SystemRandom()
            rng.shuffle(pool_sorteo)

            # 2. Filtrar bolsa aleatoria (sin exentos, sin bajas y sin 6°/10°/11°)
            bolsa_aleatoria = [
                p for p in participantes
                if str(p['matricula']).strip() not in matriculas_exentas
                and str(p['matricula']).strip() not in matriculas_baja
                and int(p.get('cuatrimestre', 0)) not in (6, 10, 11)
            ]

            # 3. Agrupar por (Grado, Grupo, Sigla Carrera) para reparto equitativo
            grupos = {}
            for alumno in bolsa_aleatoria:
                clave_grupo = (
                    int(alumno['cuatrimestre']),
                    str(alumno['grupo']).strip().upper()[:1] or 'A',
                    abreviar_carrera(alumno.get('carrera', ''))
                )
                grupos.setdefault(clave_grupo, []).append(alumno)

            # Barajar alumnos dentro de cada grupo y barajar el orden de los grupos
            claves_grupos = list(grupos.keys())
            rng.shuffle(claves_grupos)
            for clave in claves_grupos:
                rng.shuffle(grupos[clave])

            # 4. Reparto equitativo por rondas (1 casillero por grupo en cada vuelta)
            ganadores_sorteo = []
            hubo_asignacion = True
            while pool_sorteo and hubo_asignacion:
                hubo_asignacion = False
                for clave in claves_grupos:
                    if not pool_sorteo:
                        break
                    if grupos[clave]:
                        alumno = grupos[clave].pop()
                        ganadores_sorteo.append({
                            'matricula': str(alumno['matricula']).strip(),
                            'alumno': alumno['alumno'],
                            'carrera': alumno.get('carrera', ''),
                            'cuatrimestre': int(alumno['cuatrimestre']),
                            'grupo': alumno['grupo'],
                            'numero_casillero': pool_sorteo.pop(),
                            'tipo': 'Sorteo Aleatorio',
                            'motivo': 'Sorteo equitativo por grupo',
                            'periodo': periodo
                        })
                        hubo_asignacion = True

            # Los alumnos que quedaron en las listas de cada grupo pasan a no_seleccionados
            no_seleccionados = []
            for clave in claves_grupos:
                no_seleccionados.extend(grupos[clave])

            asignaciones_directas.sort(key=lambda x: x['numero_casillero'])
            ganadores_sorteo.sort(key=lambda x: x['numero_casillero'])

            return {
                'asignaciones_directas': asignaciones_directas,
                'ganadores_sorteo': ganadores_sorteo,
                'no_seleccionados': no_seleccionados,
                'casilleros_apartados': sorted(casilleros_reservados),
                'resumen': {
                    'total_casilleros': total_casilleros,
                    'directas': len(asignaciones_directas),
                    'sorteo': len(ganadores_sorteo),
                    'apartados': len(casilleros_reservados),
                    'no_seleccionados': len(no_seleccionados),
                    'casilleros_libres': len(pool_sorteo)
                }
            }, 200

        except Exception as e:
            traceback.print_exc()
            return {'message': f'Error al simular sorteo: {str(e)}'}, 500


@sorteo_bp.route('/aplicar')
class AplicarSorteo(Resource):
    def post(self):
        """
        Resetea la tabla assignments (todos entregan su casillero), inserta los nuevos
        ganadores limpios y descuenta 1 cuatrimestre a las excepciones aplicadas.
        """
        try:
            data = request.get_json() or {}
            asignaciones_directas = data.get('asignaciones_directas', [])
            ganadores_sorteo = data.get('ganadores_sorteo', [])
            periodo = data.get('periodo', '').strip()
            en_uso = data.get('en_uso', 'Si')
            hoy = datetime.now().date()

            todas = asignaciones_directas + ganadores_sorteo
            if not todas:
                return {'message': 'No hay asignaciones para aplicar.'}, 400

            # 1. Resetear todos los casilleros existentes
            Assignment.query.delete()
            db.session.flush()

            # 2. Insertar nuevas asignaciones limpias (sin datos viejos)
            nuevos_registros = []
            for item in todas:
                matricula = str(item['matricula']).strip()
                es_excepcion = item.get('tipo') == 'Excepción'

                if es_excepcion:
                    restantes_despues = max(int(item.get('cuatrimestres_restantes', 1)) - 1, 0)
                    nota = (
                        f"Excepción: {item.get('motivo')} "
                        f"(Quedan {restantes_despues} cuatrimestre(s) después de este periodo)"
                    )
                else:
                    nota = f"Asignado por Sorteo Aleatorio - {item.get('carrera', '')}".strip(' -')

                nuevo = Assignment(
                    alumno=item['alumno'],
                    cuatrimestre=int(item['cuatrimestre']),
                    grupo=str(item['grupo']).upper()[:1],
                    tutor='',                 # Limpio para capturar en Dashboard
                    celular='',               # Limpio para capturar en Dashboard
                    matricula=matricula,
                    numero_casillero=int(item['numero_casillero']),
                    periodo=periodo,
                    pagado='',
                    en_uso=en_uso,
                    fecha_prestamo=hoy,
                    foto_credencial=None,     # Sin foto anterior
                    foto_casillero=None,      # Sin foto anterior
                    notas=nota
                )
                nuevos_registros.append(nuevo)

            db.session.bulk_save_objects(nuevos_registros)

            # 3. Descontar 1 cuatrimestre a las excepciones aplicadas
            ids_excepciones = [
                item['excepcion_id']
                for item in asignaciones_directas
                if item.get('excepcion_id')
            ]
            if ids_excepciones:
                excs = ExcepcionCasillero.query.filter(
                    ExcepcionCasillero.id.in_(ids_excepciones)
                ).all()
                for exc in excs:
                    exc.cuatrimestres_restantes -= 1
                    if exc.cuatrimestres_restantes <= 0:
                        exc.cuatrimestres_restantes = 0
                        exc.activa = False

            db.session.commit()
            return {
                'message': 'Sorteo aplicado correctamente. Lista de Casilleros y Dashboard actualizados.',
                'total_asignados': len(nuevos_registros)
            }, 200

        except Exception as e:
            db.session.rollback()
            traceback.print_exc()
            return {'message': f'Error al aplicar sorteo: {str(e)}'}, 500

