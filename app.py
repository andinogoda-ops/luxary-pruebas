import os
import calendar
import io
import csv
from flask import Flask, render_template, request, redirect, url_for, flash, session, Response, jsonify
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import func
from werkzeug.utils import secure_filename
from datetime import datetime, timedelta

# --- SOPORTE PARA IMÁGENES ---
try:
    from PIL import Image
    try:
        from pillow_heif import register_heif_opener
        register_heif_opener()
    except Exception: pass
except Exception: pass

app = Flask(__name__)
app.config['SECRET_KEY'] = 'clave_secreta_super_segura'
app.config['MAX_CONTENT_LENGTH'] = 16 * 1024 * 1024 

# --- CONFIGURACIÓN DE RUTAS ---
BASE_DIR = os.path.abspath(os.path.dirname(__file__))

if os.path.exists('/app'):
    persist_dir = '/app/data'
else:
    persist_dir = os.path.join(BASE_DIR, 'data')

if not os.path.exists(persist_dir):
    os.makedirs(persist_dir, mode=0o777, exist_ok=True)

app.config['SQLALCHEMY_DATABASE_URI'] = 'sqlite:///' + os.path.join(persist_dir, 'canchas_pro.db')
app.config['SQLALCHEMY_TRACK_MODIFICATIONS'] = False

app.config['UPLOAD_FOLDER'] = os.path.join(BASE_DIR, 'static', 'uploads')
if not os.path.exists(app.config['UPLOAD_FOLDER']):
    os.makedirs(app.config['UPLOAD_FOLDER'], mode=0o777, exist_ok=True)

ALLOWED_EXTENSIONS = {'png', 'jpg', 'jpeg', 'gif', 'heic', 'heif'}
db = SQLAlchemy(app)

# --- MODELOS ---
class Administrador(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(50), nullable=False)
    password = db.Column(db.String(50), nullable=False)

class Cancha(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False)
    tipo = db.Column(db.String(50))
    precio_base = db.Column(db.Integer, nullable=False)
    imagen = db.Column(db.String(100), default='default.jpg')

class Reserva(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    cancha_id = db.Column(db.Integer, db.ForeignKey('cancha.id'), nullable=False)
    nombre_cliente = db.Column(db.String(100), nullable=False)
    telefono = db.Column(db.String(20), nullable=False)
    fecha = db.Column(db.String(20), nullable=False)
    hora = db.Column(db.Integer, nullable=False)
    precio_final = db.Column(db.Integer, nullable=False)
    estado_pago = db.Column(db.String(20), default='Pendiente')
    serie_id = db.Column(db.String(50), nullable=True)
    cancha = db.relationship('Cancha', backref='reservas')

# --- INICIALIZACIÓN ---
with app.app_context():
    db.create_all()
    if not Cancha.query.first():
        db.session.add_all([
            Cancha(nombre="Cancha 1 (F5)", tipo="Fut 5", precio_base=25000),
            Cancha(nombre="Cancha 2 (F5)", tipo="Fut 5", precio_base=25000),
            Cancha(nombre="Cancha 3 (F5)", tipo="Fut 5", precio_base=25000),
            Cancha(nombre="Futbol 7", tipo="Fut 7", precio_base=35000),
            Cancha(nombre="Cancha ESTADIO (F9)", tipo="Fut 9", precio_base=50000),
            Cancha(nombre="Fut 7 (Lado Derecho)", tipo="Fut 7", precio_base=35000)
        ])
    if not Administrador.query.first():
        db.session.add(Administrador(username='admin', password='123'))
    db.session.commit()

# --- UTILIDADES DE TIEMPO (COSTA RICA UTC-6) Y FORMATO ---
def get_cr_time():
    return datetime.utcnow() - timedelta(hours=6)

def format_hora_12h(hora_24):
    try:
        dt = datetime.strptime(str(int(hora_24)), "%H")
        return dt.strftime("%I:%M %p")
    except: return f"{hora_24}:00"

@app.context_processor
def utility_processor():
    return dict(format_hora_12h=format_hora_12h)

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS

# --- RUTAS DE CLIENTES ---
@app.route('/')
def inicio():
    canchas = Cancha.query.filter(Cancha.id != 6).all()
    return render_template('cliente_inicio.html', canchas=canchas)

@app.route('/reservar/<int:cancha_id>', methods=['GET', 'POST'])
def reservar(cancha_id):
    cancha = Cancha.query.get_or_404(cancha_id)
    if request.method == 'POST':
        nombre = request.form['nombre']
        tel = request.form['telefono']
        fecha = request.form['fecha']
        hora = int(request.form['hora'])

        final_cancha_id = cancha_id
        reservas_hora = Reserva.query.filter(Reserva.fecha == fecha, Reserva.hora == hora).all()
        ids_ocupados = [r.cancha_id for r in reservas_hora]
        
        # --- POOL UNIFICADO F5 (Canchas 1, 2, 3) ---
        if cancha_id in [1, 2, 3]:
            # Verificamos qué canchas están realmente libres
            libre_1 = not any(x in ids_ocupados for x in [1, 4, 5])
            libre_3 = not any(x in ids_ocupados for x in [3, 6, 5])
            libre_2 = not any(x in ids_ocupados for x in [2, 4, 6, 5])
            
            # Asigna la primera que encuentre libre (Asegurando la 2 como último recurso)
            if libre_1: final_cancha_id = 1
            elif libre_3: final_cancha_id = 3
            elif libre_2: final_cancha_id = 2
            else: return "Error: Las canchas de Fútbol 5 están llenas a esta hora.", 400

        # --- POOL UNIFICADO F7 (Canchas 4 y 6) ---
        elif cancha_id in [4, 6]:
            # F7 Izquierda (ocupa 1 y 2)
            libre_f7_izq = not any(x in ids_ocupados for x in [1, 2, 4, 5, 6])
            # F7 Derecha (ocupa 2 y 3)
            libre_f7_der = not any(x in ids_ocupados for x in [2, 3, 4, 5, 6])

            # Intenta darle la que el cliente eligió, si no, lo manda a la otra que esté libre
            if cancha_id == 4 and libre_f7_izq: final_cancha_id = 4
            elif cancha_id == 6 and libre_f7_der: final_cancha_id = 6
            elif libre_f7_izq: final_cancha_id = 4
            elif libre_f7_der: final_cancha_id = 6
            else: return "Error: No hay espacio para Fútbol 7 a esta hora.", 400
        
        # Guardar la reserva con la cancha final asignada
        nueva = Reserva(cancha_id=final_cancha_id, nombre_cliente=nombre, telefono=tel, fecha=fecha, hora=hora, precio_final=cancha.precio_base)
        db.session.add(nueva)
        db.session.commit()
        return render_template('cliente_exito.html', reserva=nueva)
    
    return render_template('cliente_formulario.html', cancha=cancha)

@app.route('/api/horas_ocupadas')
def horas_ocupadas():
    fecha = request.args.get('fecha')
    cancha_id = int(request.args.get('cancha_id'))
    
    reservas_del_dia = Reserva.query.filter(Reserva.fecha == fecha).all()
    horas_bloqueadas = []
    
    for h in range(8, 23):
        ids_ocupados = [r.cancha_id for r in reservas_del_dia if r.hora == h]
        
        # --- LÓGICA DE POOL PARA FÚTBOL 5 ---
        if cancha_id in [1, 2, 3]:
            libre_1 = not any(x in ids_ocupados for x in [1, 4, 5])
            libre_2 = not any(x in ids_ocupados for x in [2, 4, 6, 5])
            libre_3 = not any(x in ids_ocupados for x in [3, 6, 5])
            
            # Solo bloquea la hora en la web si ABSOLUTAMENTE TODAS las F5 están ocupadas
            if not (libre_1 or libre_2 or libre_3):
                horas_bloqueadas.append(h)
        
        # --- LÓGICA DE POOL PARA FÚTBOL 7 ---
        elif cancha_id in [4, 6]:
            libre_f7_izq = not any(x in ids_ocupados for x in [1, 2, 4, 5, 6])
            libre_f7_der = not any(x in ids_ocupados for x in [2, 3, 4, 5, 6])
            
            # Solo bloquea la hora si YA NO SE PUEDE armar ni la Izquierda ni la Derecha
            if not (libre_f7_izq or libre_f7_der):
                horas_bloqueadas.append(h)
                
        # --- LÓGICA ESTRICTA PARA FÚTBOL 9 (Ocupa todo) ---
        elif cancha_id == 5:
            if any(x in ids_ocupados for x in [1, 2, 3, 4, 5, 6]):
                horas_bloqueadas.append(h)
                
    return jsonify(horas_bloqueadas)

# --- RUTAS DE ADMINISTRADOR ---
@app.route('/admin')
def admin_panel():
    if not session.get('admin_logged'): return redirect(url_for('login'))
    hoy = get_cr_time() 
    stats = {
        'hoy': db.session.query(func.sum(Reserva.precio_final)).filter(Reserva.fecha == hoy.strftime("%Y-%m-%d")).scalar() or 0,
        'semana': db.session.query(func.sum(Reserva.precio_final)).filter(Reserva.fecha >= (hoy - timedelta(days=hoy.weekday())).strftime("%Y-%m-%d")).scalar() or 0,
        'mes': db.session.query(func.sum(Reserva.precio_final)).filter(Reserva.fecha.like(f"{hoy.strftime('%Y-%m')}%")).scalar() or 0
    }
    color_map = {1: "#00ff88", 2: "#00ff88", 3: "#00ff88", 4: "#ff4444", 6: "#ff4444", 5: "#00d1ff"}
    vista = request.args.get('vista', 'semana')
    offset = int(request.args.get('offset', 0))
    datos = {'tipo': vista}
    
    if vista == 'semana':
        lunes = (hoy - timedelta(days=hoy.weekday())) + timedelta(weeks=offset)
        fechas = [(lunes + timedelta(days=i)).strftime("%Y-%m-%d") for i in range(7)]
        reservas = Reserva.query.filter(Reserva.fecha >= fechas[0], Reserva.fecha <= fechas[-1]).all()
        for r in reservas: r.color_admin = color_map.get(r.cancha_id, "#ffffff")
        datos.update({'fechas': fechas, 'dias_nombres': [(lunes + timedelta(days=i)).strftime("%A %d/%m") for i in range(7)], 'reservas': reservas})
    else:
        mes_num = hoy.month + offset
        anio = hoy.year
        while mes_num > 12: mes_num -= 12; anio += 1
        while mes_num < 1: mes_num += 12; anio -= 1
        reservas = Reserva.query.filter(Reserva.fecha.like(f"{anio}-{mes_num:02d}%")).all()
        for r in reservas: r.color_admin = color_map.get(r.cancha_id, "#ffffff")
        datos.update({'calendario': calendar.monthcalendar(anio, mes_num), 'anio': anio, 'mes': mes_num, 'nombre_mes': f"{calendar.month_name[mes_num]} {anio}", 'reservas': reservas})
    
    return render_template('admin_panel.html', stats=stats, vista=vista, datos=datos, canchas=Cancha.query.all(), offset=offset)

@app.route('/admin/crear_reserva_form')
def admin_crear_reserva_form():
    if not session.get('admin_logged'): return redirect(url_for('login'))
    return render_template('admin_crear_reserva_form.html', canchas=Cancha.query.all())

@app.route('/admin/crear_reserva_backend', methods=['POST'])
def admin_crear_reserva_backend():
    f = request.form
    cid, f_inicio, h_ini, h_fin = int(f['cancha_id']), f['fecha_inicio'], int(f['hora_inicio']), int(f['hora_fin'])
    serie = f"SERIE_{get_cr_time().strftime('%Y%m%d%H%M%S')}" 
    precio = Cancha.query.get(cid).precio_base
    itera = (int(f.get('meses_duracion', 1)) * 4) if 'es_recurrente' in f else 1
    
    for i in range(itera):
        fecha = (datetime.strptime(f_inicio, "%Y-%m-%d") + timedelta(weeks=i)).strftime("%Y-%m-%d")
        for h in range(h_ini, h_fin):
            db.session.add(Reserva(cancha_id=cid, nombre_cliente=f['nombre_cliente'], telefono=f.get('telefono',''), fecha=fecha, hora=h, precio_final=precio, serie_id=serie))
    db.session.commit(); return redirect(url_for('admin_panel'))

@app.route('/admin/eliminar_masivo_form')
def admin_eliminar_masivo_form():
    if not session.get('admin_logged'): return redirect(url_for('login'))
    hoy = get_cr_time() 
    hoy_str = hoy.strftime("%Y-%m-%d")
    total_hoy = db.session.query(func.sum(Reserva.precio_final)).filter(Reserva.fecha == hoy_str).scalar() or 0
    stats = {'hoy': total_hoy, 'semana': 0, 'mes': 0}
    return render_template('admin_eliminar_masivo.html', canchas=Cancha.query.all(), stats=stats, vista='semana', offset=0, datos={})

@app.route('/admin/eliminar_masivo_backend', methods=['POST'])
def admin_eliminar_masivo_backend():
    if not session.get('admin_logged'): return redirect(url_for('login'))
    nombre_cliente = request.form['nombre_cliente']
    fecha_inicio = request.form['fecha_inicio']
    cancha_id = request.form.get('cancha_id')
    query = Reserva.query.filter(Reserva.nombre_cliente == nombre_cliente, Reserva.fecha >= fecha_inicio)
    
    if cancha_id and cancha_id != 'todas': query = query.filter(Reserva.cancha_id == int(cancha_id))
    reservas_a_borrar = query.all()
    cantidad = len(reservas_a_borrar)
    
    if cantidad > 0:
        for reserva in reservas_a_borrar: db.session.delete(reserva)
        db.session.commit()
        flash(f"✅ Se han eliminado {cantidad} reservas futuras de '{nombre_cliente}'.", "success")
    else:
        flash(f"⚠️ No se encontraron reservas futuras para '{nombre_cliente}'.", "warning")
    return redirect(url_for('admin_panel'))

@app.route('/admin/editar_cancha/<int:id>', methods=['GET', 'POST'])
def admin_editar_cancha(id):
    if not session.get('admin_logged'): return redirect(url_for('login'))
    c = Cancha.query.get_or_404(id)
    if request.method == 'POST':
        c.nombre = request.form['nombre']
        c.precio_base = int(request.form['precio'])
        file = request.files.get('imagen')
        if file and file.filename != '' and allowed_file(file.filename):
            ext = file.filename.rsplit('.', 1)[1].lower()
            filename = f"cancha_{c.id}_{int(get_cr_time().timestamp())}.{ext}" 
            filepath = os.path.join(app.config['UPLOAD_FOLDER'], filename)
            img = Image.open(file)
            img = img.convert("RGB")
            img.save(filepath, "JPEG", quality=85)
            c.imagen = filename
        db.session.commit()
        flash("Cancha actualizada con éxito")
        return redirect(url_for('admin_panel'))
    return render_template('admin_editar_cancha.html', cancha=c)

@app.route('/admin/configuracion', methods=['GET', 'POST'])
def admin_configuracion():
    if not session.get('admin_logged'): return redirect(url_for('login'))
    adm = Administrador.query.first()
    if request.method == 'POST':
        adm.username, adm.password = request.form['username'], request.form['password']
        db.session.commit(); flash("Datos actualizados")
    return render_template('admin_config.html', admin=adm)

@app.route('/admin/eliminar_reserva/<int:id>')
def admin_eliminar_reserva(id):
    if not session.get('admin_logged'): return redirect(url_for('login'))
    r = Reserva.query.get_or_404(id)
    tipo = request.args.get('tipo', 'unica')
    if tipo == 'serie' and r.serie_id:
        Reserva.query.filter(Reserva.serie_id == r.serie_id, Reserva.fecha >= r.fecha).delete()
    else: db.session.delete(r)
    db.session.commit(); return redirect(url_for('admin_panel'))

@app.route('/admin/toggle_pago/<int:id>')
def admin_toggle_pago(id):
    r = Reserva.query.get_or_404(id)
    r.estado_pago = 'Pagado' if r.estado_pago != 'Pagado' else 'Pendiente'
    db.session.commit(); return redirect(url_for('admin_panel'))

@app.route('/admin/eliminar_foto/<int:id>')
def admin_eliminar_foto(id):
    if not session.get('admin_logged'): return redirect(url_for('login'))
    c = Cancha.query.get_or_404(id)
    if c.imagen != 'default.jpg':
        old_path = os.path.join(app.config['UPLOAD_FOLDER'], c.imagen)
        if os.path.exists(old_path): os.remove(old_path)
        c.imagen = 'default.jpg'
        db.session.commit()
    return redirect(url_for('admin_editar_cancha', id=id))

@app.route('/admin/descargar_reporte')
def descargar_reporte():
    if not session.get('admin_logged'): return redirect(url_for('login'))
    out = io.StringIO(); writer = csv.writer(out)
    writer.writerow(['Fecha', 'Hora', 'Cancha', 'Cliente', 'Pago'])
    for r in Reserva.query.all(): writer.writerow([r.fecha, f"{r.hora}:00", r.cancha.nombre, r.nombre_cliente, r.estado_pago])
    return Response(out.getvalue(), mimetype="text/csv", headers={"Content-disposition": "attachment; filename=reporte.csv"})

@app.route('/login', methods=['GET', 'POST'])
def login():
    if request.method == 'POST':
        adm = Administrador.query.first()
        if adm and request.form['user'] == adm.username and request.form['pass'] == adm.password:
            session['admin_logged'] = True; return redirect(url_for('admin_panel'))
    return render_template('admin_login.html')

@app.route('/logout')
def logout(): session.pop('admin_logged', None); return redirect(url_for('login'))

@app.route('/debug-archivos')
def debug_archivos():
    ruta = app.config['UPLOAD_FOLDER']
    try:
        archivos = os.listdir(ruta)
        return f"<h3>Archivos encontrados en {ruta}:</h3> <p>{archivos}</p>"
    except Exception as e:
        return f"<h3>Error:</h3> <p>No se encontró la carpeta. Detalle: {e}</p>"

if __name__ == '__main__':
    port = int(os.environ.get("PORT", 5000))
    app.run(host='0.0.0.0', port=port)