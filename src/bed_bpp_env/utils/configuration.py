"""
This module loads the configurations as given in `bed-bpp_env.conf` (`ENTIRECONFIG`), defines the output folder where all simulation results are stored (`OUTPUTDIR`), and defines the path of the log file. In order to make the simulations reproducable, the loaded configuration file is copied to the output folder.

Note that importing this module does not create the output folder. It is created by `create_output_directory`, which is called when the arguments of a script are parsed, i.e., only for runs of a script.

Note.
-----
Access the variables via the module `utils`.
"""

import configparser
import datetime
import logging
import shutil
from pathlib import Path

__logger = logging.getLogger(__name__)

# define the names of the different files/folders
FILENAME_CONFIGURATION = "bed-bpp_env.conf"
"""The filename of the configuration file."""
currentOutputfname = datetime.datetime.now().strftime("%Y-%m-%d_%H-%M-%S")
fnameLogging = "logs.log"

# create the path to the configuration file
dirFile = Path(__file__).parent.resolve()
dirConfigFile = dirFile.parent.resolve()  # go one level/folder up
configFile = Path.joinpath(dirConfigFile, FILENAME_CONFIGURATION)

# create the outputfolder
dirOutput = dirFile.parents[2].resolve()  # go three levels up
dirOutput = Path.joinpath(dirOutput, f"output/{datetime.datetime.now().strftime('%Y-%m-%d')}")
OUTPUTDIR = Path.joinpath(dirOutput, currentOutputfname)
"""The output folder. It is not created before `create_output_directory` is called."""

# configure the logging module
LOGGING_FILE = Path.joinpath(OUTPUTDIR, fnameLogging)

# read the configuration from the previously defined directory
ENTIRECONFIG = configparser.ConfigParser()
__logger.info(f"loaded the configuration from {configFile}")
ENTIRECONFIG.read(configFile)

USEDCONFIGURATIONFILE = Path.joinpath(OUTPUTDIR, FILENAME_CONFIGURATION)
"""The copy of the configuration file in the output folder."""


def create_output_directory() -> None:
    """Creates the output folder and copies the configuration file into it. Calling it again has no further effect."""
    if USEDCONFIGURATIONFILE.exists():
        return

    OUTPUTDIR.mkdir(parents=True, exist_ok=True)
    shutil.copy(configFile, OUTPUTDIR)
    __logger.info(f"copied the configuration to {OUTPUTDIR}")


def read_used_configuration() -> configparser.ConfigParser:
    """
    Reads the configuration of the current run, i.e., the copy in the output folder, which may be updated by the parsed
    arguments. If the output folder was not created, the original configuration file is read.

    Returns:
        configparser.ConfigParser: The configuration of the current run.
    """
    used_configuration = configparser.ConfigParser()
    used_configuration.read(USEDCONFIGURATIONFILE if USEDCONFIGURATIONFILE.exists() else configFile)
    return used_configuration


def copy_configuration_file_to_output_directory(output_dir: Path) -> Path:
    """
    Copies the configuration file to the output directory.

    Args:
        output_directory (Path): The output directory.

    Returns:
        Path: The path to the copied configuration file.
    """
    config_file_path = Path(__file__).parents[1] / FILENAME_CONFIGURATION

    if not output_dir.exists():
        output_dir.mkdir(parents=True, exist_ok=True)

    copied_config_file_path = output_dir / FILENAME_CONFIGURATION
    shutil.copy(config_file_path, output_dir)

    return copied_config_file_path
