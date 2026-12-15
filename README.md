# Monitor de batería para macOS

Plugin de [SwiftBar](https://swiftbar.app) que añade un rayo a la barra de menú de macOS.
Al hacer clic, despliega la potencia de carga, la temperatura, el tiempo restante y la salud
de la batería.

El plugin solo lee datos del sistema: no modifica la configuración de energía ni envía
información a internet.

## Requisitos

- Mac con Apple Silicon y macOS 12 o posterior. Probado únicamente en una MacBook Air M4 con macOS 26.
- SwiftBar. El instalador ofrece instalarlo mediante [Homebrew](https://brew.sh) si no está presente.
- Python 3 de Apple, incluido en las herramientas de línea de comandos (`xcode-select --install`).

## Instalación

```bash
git clone https://github.com/Josuear10/Monitor-Bateria-MacOS.git
cd Monitor-Bateria-MacOS
./instalar.sh
```

El instalador copia `bateria.30s.py` en la carpeta de plugins de SwiftBar y abre la aplicación.
Si no hay una carpeta configurada, usa `~/SwiftBarPlugins`.

### Instalación manual

1. Instalar SwiftBar y elegir una carpeta de plugins.
2. Copiar `bateria.30s.py` en esa carpeta.
3. Ejecutar `chmod +x bateria.30s.py` dentro de ella.

El inicio automático con la sesión se activa en las preferencias de SwiftBar.

## Información disponible

| Dato | Descripción |
|---|---|
| Estado | Cargando, en espera, con batería o cargada |
| Potencia del adaptador | Potencia nominal del cargador, en W |
| Potencia real | Potencia que entra al equipo, en W |
| Voltaje y corriente | Valores medidos en la batería |
| Temperatura | Temperatura de la batería, en °C |
| Tiempo hasta el 100% | Estimación de macOS o, si no está disponible, cálculo propio |
| Salud | Capacidad máxima respecto a la de diseño y número de ciclos |

Los datos se actualizan cada 30 segundos.

## Alertas

| Situación | Nivel | Color del rayo |
|---|---|---|
| Cargador de menos de 30 W | Advertencia | Naranja |
| Entrada inferior al 50% de la potencia esperada, con batería por debajo del 80% y durante más de 2 lecturas seguidas | Advertencia | Naranja |
| Batería a más de 35 °C | Advertencia | Naranja |
| Batería a más de 40 °C | Crítico | Rojo |

Cada alerta genera una notificación de macOS, con un mínimo de 10 minutos entre avisos del
mismo tipo. También se notifica la carga completa y la pausa de la carga cerca del 80%.

## Configuración

Los umbrales se definen como variables al inicio de `bateria.30s.py`.

- Los valores de potencia corresponden a una MacBook Air M4. En una MacBook Pro conviene
  aumentar `ADAPTADOR_MIN_W` y `POTENCIA_MAX_EQUIPO_W`.
- `SOLO_RAYO = False` muestra el resumen completo en la barra de menú.

## Registro

Con el cargador conectado, cada lectura se guarda en
`~/Library/Application Support/MonitorBateria/registro.csv`. El archivo rota al superar 5 MB.

## Simulación

La opción `--simular` permite comprobar las alertas sin enviar notificaciones ni escribir archivos:

```bash
./bateria.30s.py --simular '{"_temp_c": 42}'
./bateria.30s.py --simular '{"AdapterDetails": {"Watts": 20}}'
```

## Problemas frecuentes

- **Las notificaciones no aparecen:** el permiso se encuentra en Ajustes del Sistema →
  Notificaciones → Editor de Scripts.
- **El estado indica "En espera" al conectar el cargador:** macOS puede tardar hasta un minuto
  en actualizar los datos de la batería.

## Desinstalación

```bash
./desinstalar.sh
```

El script elimina el plugin y conserva SwiftBar y el registro de lecturas.
