# app/routes/horarios.py
from flask_restx import Namespace, Resource, fields
from flask import request
from .models import Horario, db
import json

horarios_namespace = Namespace('horarios', description='Operaciones de horarios de laboratorios')

# Modelo para Swagger
horario_model = horarios_namespace.model('Horario', {
    'dia': fields.String(required=True, description='Día de la semana'),
    'materia': fields.String(required=True),
    'docente': fields.String(required=True),
    'grupo': fields.String(required=True),
    'laboratorio': fields.String(required=True),
    'duracion': fields.String(),
    'horaInicio': fields.String(required=True, example="13:30"),
    'horaFin': fields.String(required=True, example="15:30"),
    'responsable_cierre': fields.String(),
    'programas': fields.List(fields.String, description='Ej: ["Clase Teórica"]'),
    'logo_carrera': fields.String(description='Ruta al logo de la carrera'),
    'logo_area': fields.String(description='Ruta al logo del área/laboratorio')
})

@horarios_namespace.route('')
class HorariosList(Resource):
    @horarios_namespace.doc('list_horarios')
    def get(self):
        """Lista todos los horarios"""
        horarios = Horario.query.all()
        return [h.to_dict() for h in horarios], 200

    @horarios_namespace.doc('create_horario')
    @horarios_namespace.expect(horario_model)
    def post(self):
        """Crear un nuevo horario"""
        data = request.json
        try:
            nuevo = Horario(
                dia=data['dia'],
                materia=data['materia'],
                docente=data['docente'],
                grupo=data['grupo'],
                laboratorio=data['laboratorio'],
                duracion=data.get('duracion'),
                horaInicio=data['horaInicio'],
                horaFin=data['horaFin'],
                responsable_cierre=data.get('responsable_cierre'),
                programas=json.dumps(data.get('programas', [])),
                logo_carrera=data.get('logo_carrera'),
                logo_area=data.get('logo_area')
            )
            db.session.add(nuevo)
            db.session.commit()
            return nuevo.to_dict(), 201
        except Exception as e:
            return {'error': str(e)}, 400

@horarios_namespace.route('/<int:id>')
class HorarioResource(Resource):
    @horarios_namespace.doc('get_horario')
    def get(self, id):
        """Obtener un horario por ID"""
        horario = Horario.query.get_or_404(id)
        return horario.to_dict(), 200

    @horarios_namespace.doc('update_horario')
    @horarios_namespace.expect(horario_model)
    def put(self, id):
        """Actualizar un horario"""
        horario = Horario.query.get_or_404(id)
        data = request.json
        try:
            horario.dia = data['dia']
            horario.materia = data['materia']
            horario.docente = data['docente']
            horario.grupo = data['grupo']
            horario.laboratorio = data['laboratorio']
            horario.duracion = data.get('duracion')
            horario.horaInicio = data['horaInicio']
            horario.horaFin = data['horaFin']
            horario.responsable_cierre = data.get('responsable_cierre')
            horario.programas = json.dumps(data.get('programas', []))
            horario.logo_carrera = data.get('logo_carrera')
            horario.logo_area = data.get('logo_area')

            db.session.commit()
            return horario.to_dict(), 200
        except Exception as e:
            return {'error': str(e)}, 400

    @horarios_namespace.doc('delete_horario')
    def delete(self, id):
        """Eliminar un horario"""
        horario = Horario.query.get_or_404(id)
        db.session.delete(horario)
        db.session.commit()
        return {'message': 'Horario eliminado'}, 200


import csv
import io

@horarios_namespace.route('/importar-csv')
class HorariosImportCSV(Resource):
    def post(self):
        """Reemplaza todos los horarios cargando un archivo CSV"""
        if 'file' not in request.files:
            return {'error': 'Debes subir un archivo .csv'}, 400

        file = request.files['file']
        reemplazar = request.form.get('reemplazar', 'true').lower() == 'true'

        try:
            raw = file.read()
            try:
                contenido = raw.decode('utf-8-sig')
            except UnicodeDecodeError:
                contenido = raw.decode('latin-1')

            reader = csv.DictReader(io.StringIO(contenido))
            nuevos = []

            for fila in reader:
                dia = (fila.get('dia') or '').strip()
                materia = (fila.get('materia') or '').strip()
                docente = (fila.get('docente') or '').strip()
                grupo = (fila.get('grupo') or '').strip()
                laboratorio = (fila.get('laboratorio') or '').strip()
                hora_inicio = (fila.get('horaInicio') or '').strip()
                hora_fin = (fila.get('horaFin') or '').strip()

                if not (dia and materia and grupo and laboratorio and hora_inicio and hora_fin):
                    continue

                nuevos.append(Horario(
                    dia=dia,
                    materia=materia,
                    docente=docente,
                    grupo=grupo,
                    laboratorio=laboratorio,
                    duracion=(fila.get('duracion') or '').strip(),
                    horaInicio=hora_inicio,
                    horaFin=hora_fin,
                    responsable_cierre=(fila.get('responsable_cierre') or '').strip(),
                    programas=(fila.get('programas') or '["Clase"]').strip(),
                    logo_carrera=(fila.get('logo_carrera') or '').strip(),
                    logo_area=(fila.get('logo_area') or '').strip()
                ))

            if not nuevos:
                return {'error': 'El CSV no contiene filas válidas.'}, 400

            if reemplazar:
                Horario.query.delete()
                db.session.flush()

            db.session.bulk_save_objects(nuevos)
            db.session.commit()

            return {
                'message': f'Se importaron {len(nuevos)} horarios correctamente.',
                'total': len(nuevos)
            }, 201

        except Exception as e:
            db.session.rollback()
            return {'error': f'Error al importar CSV: {str(e)}'}, 500


