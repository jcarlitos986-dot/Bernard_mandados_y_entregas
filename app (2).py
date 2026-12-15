

App
 · PY
import os
import sqlite3
from contextlib import closing
from datetime import datetime
 
import pandas as pd
import pydeck as pdk
import streamlit as st
 
try:
    from geopy.geocoders import Nominatim
    GEOPY_DISPONIBLE = True
except ImportError:
    GEOPY_DISPONIBLE = False
 
st.set_page_config(page_title="Bernard Mandados y Entregas", layout="wide")
 
# ---------------------------------------------------------------------------
# Configuración
# ---------------------------------------------------------------------------
DB_FILE = "pedidos_reparto.db"
CSV_LEGADO = "pedidos_reparto.csv"  # se importa una sola vez si existe
 
CIUDAD_REFERENCIA = "Tlaxiaco, Oaxaca, México"  # se agrega a las búsquedas de direcciones
LAT_DEFAULT = 17.8077
LON_DEFAULT = -97.7788
 
SERVICIOS = ["Moto taxi", "Servicio de paquetería", "Mandados"]
OPCIONES_COBRO = ["Efectivo", "Transferencia", "Terminal"]
OPCIONES_PAGO = ["Al recoger", "Al entregar"]
ESTADOS = ["Pendiente", "En camino", "Entregado"]
 
# Nombre interno (BD) -> nombre mostrado (CSV / tablas)
MAPA_COLUMNAS = {
    "id": "ID",
    "fecha": "Fecha",
    "cliente": "Cliente",
    "telefono": "Teléfono",
    "servicio": "Servicio",
    "origen": "Origen",
    "destino": "Destino",
    "origen_lat": "Origen_Lat",
    "origen_lon": "Origen_Lon",
    "destino_lat": "Destino_Lat",
    "destino_lon": "Destino_Lon",
    "monto": "Monto",
    "forma_cobro": "Forma de cobro",
    "forma_pago": "Forma de pago",
    "estado": "Estado",
}
COLUMNAS_BD = list(MAPA_COLUMNAS.keys())
COLUMNAS = list(MAPA_COLUMNAS.values())
INVERSO = {v: k for k, v in MAPA_COLUMNAS.items()}
 
 
# ---------------------------------------------------------------------------
# Base de datos
# ---------------------------------------------------------------------------
def conectar():
    return sqlite3.connect(DB_FILE, timeout=15)
 
 
def normalizar(df):
    """Limpia un DataFrame (con nombres de columnas de CSV) para guardarlo en la BD."""
    df = df.copy()
 
    # ID numérico y único
    if "ID" not in df.columns:
        df["ID"] = pd.NA
    df["ID"] = pd.to_numeric(df["ID"], errors="coerce")
    df = df.drop_duplicates(subset=["ID"], keep="last") if df["ID"].notna().any() else df
    faltantes = df["ID"].isna()
    if faltantes.any():
        maximo = int(df["ID"].max()) if df["ID"].notna().any() else 0
        df.loc[faltantes, "ID"] = range(maximo + 1, maximo + 1 + faltantes.sum())
    df["ID"] = df["ID"].astype(int)
 
    # Textos
    for col in ["Cliente", "Teléfono", "Servicio", "Origen", "Destino",
                "Forma de cobro", "Forma de pago"]:
        if col not in df.columns:
            df[col] = "Sin especificar"
        df[col] = df[col].fillna("Sin especificar").astype(str)
 
    # Estado válido
    if "Estado" not in df.columns:
        df["Estado"] = "Pendiente"
    df["Estado"] = df["Estado"].where(df["Estado"].isin(ESTADOS), "Pendiente")
 
    # Monto
    if "Monto" not in df.columns:
        df["Monto"] = 0.0
    df["Monto"] = pd.to_numeric(df["Monto"], errors="coerce").fillna(0.0)
 
    # Fecha
    ahora = datetime.now().strftime("%Y-%m-%d %H:%M")
    if "Fecha" not in df.columns:
        df["Fecha"] = ahora
    df["Fecha"] = df["Fecha"].fillna(ahora).astype(str)
 
    # Coordenadas (pueden quedar vacías)
    for col in ["Origen_Lat", "Origen_Lon", "Destino_Lat", "Destino_Lon"]:
        if col not in df.columns:
            df[col] = pd.NA
        df[col] = pd.to_numeric(df[col], errors="coerce")
 
    return df[COLUMNAS]
 
 
def reemplazar_todo(df):
    """Reemplaza todo el contenido de la tabla con df (nombres de columnas de CSV)."""
    df_bd = df.rename(columns=INVERSO)[COLUMNAS_BD]
    df_bd = df_bd.astype(object).where(df_bd.notna(), None)
    with closing(conectar()) as conn, conn:
        conn.execute("DELETE FROM pedidos")
        conn.executemany(
            f"INSERT INTO pedidos ({', '.join(COLUMNAS_BD)}) "
            f"VALUES ({', '.join('?' * len(COLUMNAS_BD))})",
            df_bd.values.tolist(),
        )
 
 
def init_db():
    with closing(conectar()) as conn, conn:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS pedidos (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                fecha TEXT NOT NULL,
                cliente TEXT NOT NULL,
                telefono TEXT,
                servicio TEXT,
                origen TEXT,
                destino TEXT,
                origen_lat REAL,
                origen_lon REAL,
                destino_lat REAL,
                destino_lon REAL,
                monto REAL DEFAULT 0,
                forma_cobro TEXT,
                forma_pago TEXT,
                estado TEXT DEFAULT 'Pendiente'
            )
            """
        )
        total = conn.execute("SELECT COUNT(*) FROM pedidos").fetchone()[0]
 
    # Migración única desde el CSV anterior
    if total == 0 and os.path.exists(CSV_LEGADO):
        try:
            reemplazar_todo(normalizar(pd.read_csv(CSV_LEGADO)))
            os.rename(CSV_LEGADO, CSV_LEGADO + ".migrado")
        except Exception as e:
            st.warning(f"No se pudo migrar el CSV anterior: {e}")
 
 
def cargar_df():
    """Lee SIEMPRE desde la BD, así varias sesiones ven los mismos datos."""
    with closing(conectar()) as conn:
        df = pd.read_sql_query("SELECT * FROM pedidos ORDER BY id", conn)
    return df.rename(columns=MAPA_COLUMNAS)[COLUMNAS]
 
 
def insertar_pedido(d):
    with closing(conectar()) as conn, conn:
        cur = conn.execute(
            """
            INSERT INTO pedidos (fecha, cliente, telefono, servicio, origen, destino,
                                 origen_lat, origen_lon, destino_lat, destino_lon,
                                 monto, forma_cobro, forma_pago, estado)
            VALUES (:fecha, :cliente, :telefono, :servicio, :origen, :destino,
                    :origen_lat, :origen_lon, :destino_lat, :destino_lon,
                    :monto, :forma_cobro, :forma_pago, 'Pendiente')
            """,
            d,
        )
        return cur.lastrowid
 
 
def actualizar_estado(pedido_id, estado):
    with closing(conectar()) as conn, conn:
        conn.execute("UPDATE pedidos SET estado = ? WHERE id = ?", (estado, pedido_id))
 
 
# ---------------------------------------------------------------------------
# Geocodificación
# ---------------------------------------------------------------------------
@st.cache_data(ttl=600, show_spinner=False)
def geocodificar(direccion):
    """Devuelve (lat, lon) o None si no se pudo encontrar."""
    if not GEOPY_DISPONIBLE or not direccion.strip():
        return None
    try:
        consulta = direccion
        if CIUDAD_REFERENCIA.split(",")[0].lower() not in direccion.lower():
            consulta = f"{direccion}, {CIUDAD_REFERENCIA}"
        geo = Nominatim(user_agent="bernard_mandados_entregas")
        loc = geo.geocode(consulta, timeout=10)
        if loc:
            return (loc.latitude, loc.longitude)
    except Exception:
        pass
    return None
 
 
def resolver_coordenadas(direccion, lat_manual, lon_manual):
    """Usa coordenadas manuales si se capturaron; si no, intenta geocodificar."""
    if lat_manual != 0.0 or lon_manual != 0.0:
        return lat_manual, lon_manual, True
    resultado = geocodificar(direccion)
    if resultado:
        return resultado[0], resultado[1], True
    return None, None, False
 
 
# ---------------------------------------------------------------------------
# Inicio
# ---------------------------------------------------------------------------
init_db()
df_actual = cargar_df()
 
st.title("Bernard Mandados y Entregas")
 
tab1, tab2, tab3 = st.tabs(["Registrar Pedido", "Lista de Entregas", "Actualizar Estado"])
 
# ---------------------------------------------------------------------------
# Registrar pedido
# ---------------------------------------------------------------------------
with tab1:
    st.header("Nuevo Pedido")
    if not GEOPY_DISPONIBLE:
        st.info("Instala `geopy` para ubicar las direcciones automáticamente en el mapa.")
 
    with st.form("formulario_envio", clear_on_submit=True):
        c1, c2 = st.columns(2)
        cliente = c1.text_input("Nombre del Cliente")
        telefono = c2.text_input("Teléfono del Cliente (opcional)")
 
        c3, c4 = st.columns(2)
        servicio = c3.selectbox("Tipo de Servicio", SERVICIOS)
        monto = c4.number_input("Monto del servicio ($)", min_value=0.0, step=10.0, format="%.2f")
 
        col_orig, col_dest = st.columns(2)
        origen = col_orig.text_input("Punto de Recogida (Dirección)")
        destino = col_dest.text_input("Punto de Destino (Dirección)")
 
        with st.expander("Coordenadas manuales (opcional)"):
            st.caption(
                "Déjalas en 0 para que la app ubique la dirección automáticamente. "
                "Captúralas solo si la dirección no se encuentra."
            )
            m1, m2 = st.columns(2)
            orig_lat = m1.number_input("Latitud Recogida", value=0.0, format="%.6f")
            orig_lon = m1.number_input("Longitud Recogida", value=0.0, format="%.6f")
            dest_lat = m2.number_input("Latitud Destino", value=0.0, format="%.6f")
            dest_lon = m2.number_input("Longitud Destino", value=0.0, format="%.6f")
 
        c5, c6 = st.columns(2)
        cobro = c5.selectbox("Forma de Cobro", OPCIONES_COBRO)
        pago = c6.selectbox("Forma de Pago", OPCIONES_PAGO)
 
        submitted = st.form_submit_button("Guardar Pedido")
 
    if submitted:
        if not (cliente.strip() and origen.strip() and destino.strip()):
            st.warning("Por favor completa nombre, recogida y destino")
        else:
            with st.spinner("Ubicando direcciones..."):
                olat, olon, ok_o = resolver_coordenadas(origen.strip(), orig_lat, orig_lon)
                dlat, dlon, ok_d = resolver_coordenadas(destino.strip(), dest_lat, dest_lon)
 
            nuevo_id = insertar_pedido({
                "fecha": datetime.now().strftime("%Y-%m-%d %H:%M"),
                "cliente": cliente.strip(),
                "telefono": telefono.strip() or "Sin especificar",
                "servicio": servicio,
                "origen": origen.strip(),
                "destino": destino.strip(),
                "origen_lat": olat,
                "origen_lon": olon,
                "destino_lat": dlat,
                "destino_lon": dlon,
                "monto": float(monto),
                "forma_cobro": cobro,
                "forma_pago": pago,
            })
            st.success(f"Pedido #{nuevo_id} registrado correctamente")
            if not ok_o:
                st.warning("No se pudo ubicar la dirección de recogida; no aparecerá en el mapa.")
            if not ok_d:
                st.warning("No se pudo ubicar la dirección de destino; no aparecerá en el mapa.")
            df_actual = cargar_df()
 
# ---------------------------------------------------------------------------
# Lista de entregas
# ---------------------------------------------------------------------------
with tab2:
    st.header("Lista de Entregas")
    f1, f2 = st.columns(2)
    estado_filtro = f1.selectbox("Filtrar por estado:", ["Todos"] + ESTADOS)
    servicio_filtro = f2.selectbox("Filtrar por servicio:", ["Todos"] + SERVICIOS)
 
    df_f = df_actual.copy()
    if estado_filtro != "Todos":
        df_f = df_f[df_f["Estado"] == estado_filtro]
    if servicio_filtro != "Todos":
        df_f = df_f[df_f["Servicio"] == servicio_filtro]
 
    if df_f.empty:
        st.info("No hay pedidos para mostrar")
    else:
        m1, m2, m3 = st.columns(3)
        m1.metric("Pedidos", len(df_f))
        m2.metric("Pendientes / en camino", int((df_f["Estado"] != "Entregado").sum()))
        m3.metric("Monto total", f"${df_f['Monto'].sum():,.2f}")
 
        st.dataframe(
            df_f[["ID", "Fecha", "Cliente", "Teléfono", "Servicio", "Origen", "Destino",
                  "Monto", "Forma de cobro", "Forma de pago", "Estado"]],
            width="stretch",
            hide_index=True,
            column_config={"Monto": st.column_config.NumberColumn(format="$%.2f")},
        )
 
        st.subheader("Mapa de Rutas y Ubicaciones")
        df_mapa = df_f.dropna(subset=["Origen_Lat", "Origen_Lon", "Destino_Lat", "Destino_Lon"])
        sin_mapa = len(df_f) - len(df_mapa)
        if sin_mapa:
            st.caption(f"{sin_mapa} pedido(s) sin coordenadas no se muestran en el mapa.")
 
        if df_mapa.empty:
            st.info("Ningún pedido tiene coordenadas para mostrar en el mapa")
        else:
            puntos, rutas = [], []
            for _, row in df_mapa.iterrows():
                puntos.append({
                    "lat": row["Origen_Lat"], "lon": row["Origen_Lon"],
                    "info": f"#{row['ID']} Origen: {row['Cliente']}",
                    "color": [0, 200, 0, 200],
                })
                puntos.append({
                    "lat": row["Destino_Lat"], "lon": row["Destino_Lon"],
                    "info": f"#{row['ID']} Destino: {row['Cliente']}",
                    "color": [200, 0, 0, 200],
                })
                rutas.append({
                    "from_lat": row["Origen_Lat"], "from_lon": row["Origen_Lon"],
                    "to_lat": row["Destino_Lat"], "to_lon": row["Destino_Lon"],
                    "info": f"Ruta #{row['ID']} ({row['Cliente']})",
                })
 
            df_puntos = pd.DataFrame(puntos)
            df_rutas = pd.DataFrame(rutas)
 
            view_state = pdk.ViewState(
                latitude=float(df_puntos["lat"].mean()),
                longitude=float(df_puntos["lon"].mean()),
                zoom=13,
                pitch=30,
            )
            line_layer = pdk.Layer(
                "LineLayer", df_rutas,
                get_source_position=["from_lon", "from_lat"],
                get_target_position=["to_lon", "to_lat"],
                get_color=[255, 140, 0, 255], get_width=5, pickable=True,
            )
            scatter_layer = pdk.Layer(
                "ScatterplotLayer", df_puntos,
                get_position=["lon", "lat"], get_color="color",
                get_radius=80, pickable=True,
            )
            st.pydeck_chart(pdk.Deck(
                layers=[line_layer, scatter_layer],
                initial_view_state=view_state,
                tooltip={"text": "{info}"},
            ))
 
# ---------------------------------------------------------------------------
# Actualizar estado
# ---------------------------------------------------------------------------
with tab3:
    st.header("Actualizar Estado de Pedido")
    if df_actual.empty:
        st.info("No hay pedidos registrados")
    else:
        por_id = df_actual.set_index("ID")
        id_update = st.selectbox(
            "Pedido a actualizar",
            options=df_actual["ID"].tolist()[::-1],  # más recientes primero
            format_func=lambda i: f"#{i} - {por_id.at[i, 'Cliente']} ({por_id.at[i, 'Estado']})",
        )
        estado_actual = por_id.at[id_update, "Estado"]
        indice = ESTADOS.index(estado_actual) if estado_actual in ESTADOS else 0
        nuevo_estado = st.radio("Cambiar estado a:", ESTADOS, index=indice, horizontal=True)
 
        if st.button("Actualizar Estado", type="primary"):
            actualizar_estado(int(id_update), nuevo_estado)
            st.success(f"Pedido #{id_update} actualizado a '{nuevo_estado}'")
            st.rerun()
 
# ---------------------------------------------------------------------------
# Respaldo
# ---------------------------------------------------------------------------
st.divider()
st.header("Respaldo de Datos")
st.download_button(
    "Descargar pedidos (CSV)",
    data=df_actual.to_csv(index=False).encode("utf-8-sig"),
    file_name=f"pedidos_reparto_{datetime.now():%Y%m%d_%H%M}.csv",
    mime="text/csv",
    width="stretch",
)
 
archivo = st.file_uploader("Restaurar desde CSV", type="csv")
if archivo is not None:
    st.warning("Restaurar reemplaza TODOS los pedidos actuales. Descarga un respaldo antes.")
    confirmar = st.checkbox("Entiendo que se reemplazarán los pedidos actuales")
    if st.button("Restaurar respaldo", width="stretch", disabled=not confirmar):
        try:
            df_nuevo = pd.read_csv(archivo)
            requeridas = {"Cliente", "Origen", "Destino"}
            if requeridas.issubset(df_nuevo.columns):
                reemplazar_todo(normalizar(df_nuevo))
                st.success("Respaldo restaurado")
                st.rerun()
            else:
                st.error("El CSV debe incluir al menos las columnas: Cliente, Origen y Destino")
        except Exception as e:
            st.error(f"No se pudo leer el archivo: {e}")
 
