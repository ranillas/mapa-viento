import os
import bz2
import json
import re
import requests
import numpy as np
import xarray as xr

URL_BASE_NWP = "https://opendata.dwd.de/weather/nwp/icon-eu/grib"
JSON_OUTPUT = "viento-espana.json"

def crear_sesion_http():
    session = requests.Session()
    session.headers.update({
        'User-Agent': 'Mozilla/5.0 (Windows NT 10.0; Win64; x64)',
        'Accept': '*/*'
    })
    return session

def descargar_y_abrir_variable(session, var_folder, file_prefix):
    """
    Busca la corrida más reciente que tenga el archivo _000_ completo,
    lo descarga, lo descomprime y verifica que xarray puede abrirlo.
    Si una corrida está a medio subir o corrupta, retrocede a la anterior.
    """
    corridas = ["00", "03", "06", "09", "12", "15", "18", "21"]
    file_bz2 = f"{file_prefix}.grib2.bz2"
    file_grib = f"{file_prefix}.grib2"

    for corrida in reversed(corridas):
        url_folder = f"{URL_BASE_NWP}/{corrida}/{var_folder}/"
        try:
            print(f"Escaneando corrida {corrida} para {var_folder}...")
            resp = session.get(url_folder, timeout=15)
            if resp.status_code != 200:
                continue

            patron = r'href=["\']([^"\']+\.grib2\.bz2)["\']'
            archivos = re.findall(patron, resp.text, re.IGNORECASE)
            archivos_paso0 = [f for f in archivos if "_000_" in f]

            if not archivos_paso0:
                print(f"  -> Corrida {corrida} sin paso _000_ aún.")
                continue

            archivo_elegido = archivos_paso0[0]
            url_completa = url_folder + archivo_elegido
            print(f"  -> Descargando: {archivo_elegido}")

            r_file = session.get(url_completa, stream=True, timeout=60)
            r_file.raise_for_status()

            with open(file_bz2, 'wb') as f:
                for chunk in r_file.iter_content(chunk_size=65536):
                    if chunk:
                        f.write(chunk)

            with bz2.BZ2File(file_bz2, 'rb') as source, open(file_grib, 'wb') as target:
                target.write(source.read())

            if os.path.exists(file_bz2):
                os.remove(file_bz2)

            # Verificamos que el GRIB sea válido y legible antes de darlo por bueno
            ds = xr.open_dataset(file_grib, engine='cfgrib')
            print(f"  -> ✅ Corrida {corrida} ({var_folder}) validada correctamente.")
            return ds, file_grib

        except Exception as e:
            print(f"  -> ⚠️ Falló corrida {corrida} para {var_folder} ({e}). Probando anterior...")
            for tmp in (file_bz2, file_grib):
                if os.path.exists(tmp):
                    os.remove(tmp)

    raise RuntimeError(f"Ninguna corrida disponible produjo un GRIB válido para {var_folder}")

try:
    session = crear_sesion_http()

    ds_u, file_u = descargar_y_abrir_variable(session, "u_10m", "u10")
    ds_v, file_v = descargar_y_abrir_variable(session, "v_10m", "v10")

    var_u_name = list(ds_u.data_vars.keys())[0]
    var_v_name = list(ds_v.data_vars.keys())[0]

    u_sub = ds_u[var_u_name].where(
        (ds_u.latitude >= 35.0) & (ds_u.latitude <= 44.5) &
        (ds_u.longitude >= -10.0) & (ds_u.longitude <= 4.5),
        drop=True
    )
    v_sub = ds_v[var_v_name].where(
        (ds_v.latitude >= 35.0) & (ds_v.latitude <= 44.5) &
        (ds_v.longitude >= -10.0) & (ds_v.longitude <= 4.5),
        drop=True
    )

    lats = u_sub.latitude.values
    lons = u_sub.longitude.values
    u_vals = u_sub.values
    v_vals = v_sub.values

    ny, nx = u_vals.shape

    wind_data = [
        {
            "header": {
                "parameterCategory": 2,
                "parameterNumber": 2,
                "nx": int(nx),
                "ny": int(ny),
                "basicAngle": 0,
                "subCenter": 0,
                "lo1": float(lons.min()),
                "la1": float(lats.max()),
                "lo2": float(lons.max()),
                "la2": float(lats.min()),
                "dx": float(abs(lons[1] - lons[0])) if len(lons) > 1 else 0.0625,
                "dy": float(abs(lats[1] - lats[0])) if len(lats) > 1 else 0.0625
            },
            "data": np.nan_to_num(u_vals).flatten().tolist()
        },
        {
            "header": {
                "parameterCategory": 2,
                "parameterNumber": 3,
                "nx": int(nx),
                "ny": int(ny),
                "basicAngle": 0,
                "subCenter": 0,
                "lo1": float(lons.min()),
                "la1": float(lats.max()),
                "lo2": float(lons.max()),
                "la2": float(lats.min()),
                "dx": float(abs(lons[1] - lons[0])) if len(lons) > 1 else 0.0625,
                "dy": float(abs(lats[1] - lats[0])) if len(lats) > 1 else 0.0625
            },
            "data": np.nan_to_num(v_vals).flatten().tolist()
        }
    ]

    with open(JSON_OUTPUT, 'w') as f:
        json.dump(wind_data, f)

    ds_u.close()
    ds_v.close()
    for f in [file_u, file_v]:
        if os.path.exists(f):
            os.remove(f)

    print("✅ Archivo viento-espana.json generado correctamente.")

except Exception as e:
    print(f"❌ Error crítico: {e}")
    raise e
