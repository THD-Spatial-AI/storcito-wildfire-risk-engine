import shutil
import re
import rasterio
import numpy as np
import numpy.typing as npt
import matplotlib.pyplot as plt
from matplotlib.figure import Figure
from matplotlib.axes import Axes

from pathlib import Path
from itertools import batched
from dataclasses import dataclass

from rasterio.warp import calculate_default_transform, reproject, Resampling
from datetime import datetime

DEFAULT_PLOT={
    'figure':{'figsize':(8,6),'tight_layout':True},
    'imshow':{'cmap':'Reds'},
    'save':{'dpi':300,'bbox_inches':'tight'}
}

@dataclass
class ParsedFilename:
    fecha_inicio: datetime
    fecha_fin: datetime
    satelite: str
    nivel: str
    banda: str
    filename: str

    @property
    def id(self) -> str:
        return f"{self.fecha_inicio.strftime('%Y%m%d%H%M')}_{self.fecha_fin.strftime('%Y%m%d%H%M')}_{self.satelite}_{self.nivel}"

def parse_filename(filename: str, date_format: str = "%Y-%m-%d-%H_%M") -> ParsedFilename:
    """Parsea nombres de archivo con el patrón Sentinel-2."""

    # TODO: Incorporar estructurad de expresion regular para otros satelites

    full_pattern = re.compile(
        r"(?P<fecha_inicio>\d{4}-\d{2}-\d{2}-\d{2}_\d{2})_"
        r"(?P<fecha_fin>\d{4}-\d{2}-\d{2}-\d{2}_\d{2})_"
        r"(?P<satelite>Sentinel-\d+)_"
        r"(?P<nivel>L\d[A-Z])_"
        r"(?P<banda>B\d+A?)_\(Raw\).tiff"
    )
    
    match = full_pattern.match(filename)

    if match:
        return ParsedFilename(
            fecha_inicio=datetime.strptime(match.group('fecha_inicio'), date_format),
            fecha_fin=datetime.strptime(match.group('fecha_fin'), date_format),
            satelite=match.group('satelite'),
            nivel=match.group('nivel'),
            banda=match.group('banda'),
            filename=filename
            )
    else:
        raise ValueError(f"Filename '{filename}' does not match the expected pattern.")

def band_date_sort(file:str):
    if info:=parse_filename(file):
        return (info.satelite,info.banda,info.fecha_inicio)
    else:
        raise ValueError(f"Filename '{file}' does not match expected pattern.")

def sort_time_comparative(band_folder:Path|None=None,date_format:str="%Y-%m-%d-%H_%M")->None:

    if not band_folder:
        band_folder=Path("data/INPUT")

    band_folder.mkdir(parents=True, exist_ok=True)

    pre_fire_folder=band_folder/"PRE_FIRE"
    post_fire_folder=band_folder/"POST_FIRE"

    archivos= [file.name for file in band_folder.iterdir() if file.is_file()]

    if len(archivos)<2:
        return
    
    pre_fire_folder.mkdir(parents=True, exist_ok=True)
    post_fire_folder.mkdir(parents=True, exist_ok=True)

    it = sorted(archivos,key=band_date_sort)


    for prev_fire,post_fire in batched(it,2):

        prev_data=parse_filename(prev_fire,date_format=date_format)
        post_data=parse_filename(post_fire,date_format=date_format)


        if prev_data and post_data:

            if prev_data.banda != post_data.banda:
                raise ValueError(f"Mismatched bands: \n{prev_fire} \n and \n{post_fire} do not belong to the same band.")

            shutil.move(band_folder/prev_fire,pre_fire_folder/prev_fire)
            shutil.move(band_folder/post_fire,post_fire_folder/post_fire)

def default_imshow(array: npt.NDArray, title: str, colorbar_params: dict | None = None) -> tuple[Figure, Axes]:
    """Muestra un array como imagen con colorbar y configuración por defecto."""
    if colorbar_params is None:
        colorbar_params = {}
    
    fig1, ax1 = plt.subplots(**DEFAULT_PLOT['figure'])

    img1 = ax1.imshow(array, **DEFAULT_PLOT['imshow'])
    fig1.colorbar(img1, ax=ax1, **colorbar_params)
    ax1.set_title(title)

    return fig1, ax1

def save_file(array: npt.NDArray, id_name: str, output_folder: Path|str, meta: dict, type_name: str|None = None,
              extensions: list[str]|str =['tif', 'tiff'],meta_intact:bool=False,fig:Figure|None=None) -> tuple[Path, ...]:

    output_folder = Path(output_folder)
    if not meta:
        meta={}

    meta_i = meta.copy()
    if not meta_intact:
        meta_i.update(driver='GTiff', dtype='float32', count=1)
    if str(meta_i.get('driver', '')).lower() == 'gtiff':
        output_dtype = np.dtype(meta_i.get('dtype', 'float32'))
        meta_i.setdefault('compress', 'deflate')
        meta_i.setdefault('predictor', 3 if output_dtype.kind == 'f' else 2)
        meta_i.setdefault('tiled', True)
        meta_i.setdefault('blockxsize', 256)
        meta_i.setdefault('blockysize', 256)
        meta_i.setdefault('bigtiff', 'IF_SAFER')


    file_name=f'{id_name}_({type_name})' if type_name else f'{id_name}'

    extension_list = [extensions] if isinstance(extensions, str) else extensions
    for extension in extension_list:
        ext_folder = output_folder / f'{extension.upper()}s'
        ext_folder.mkdir(parents=True, exist_ok=True)

    files_2_save = tuple(
        output_folder / f'{extension.upper()}s' / f'{file_name}.{extension}'
        for extension in extension_list
    )
    
    for file in files_2_save:

        if file.suffix=='.png':
            if not fig:
                raise ValueError("Figure must be provided to save PNG files.")

            fig.savefig(file, **DEFAULT_PLOT['save'])

        else:
            with rasterio.open(file, 'w', **meta_i) as dst:
                target_dtype = np.dtype(meta_i.get('dtype', 'float32'))
                dst.write(array.astype(target_dtype, copy=False), 1)

    if fig:
        plt.close(fig)

    return files_2_save

def reproject_raster(src_path:str|Path, dst_crs:str = "EPSG:32629")->tuple[np.ndarray, dict]:
    with rasterio.open(src_path) as src:

        transform, width, height = calculate_default_transform(src.crs, dst_crs, src.width, src.height, *src.bounds)
        kwargs = src.meta.copy()
        kwargs.update({'crs': dst_crs, 'transform': transform, 'width': width, 'height': height})

        dest_array = np.empty((height, width), dtype=src.dtypes[0]) #type: ignore

        reproject(source=rasterio.band(src, 1), destination=dest_array,
                    src_transform=src.transform, src_crs=src.crs,
                    dst_transform=transform, dst_crs=dst_crs, resampling=Resampling.nearest)
        
        return dest_array, kwargs

if __name__ == "__main__":

    sort_time_comparative()
