"""Utilities related to working with files and versioning them."""

import os
import re

import shutil
from bmaya.core import log


def version_file(filepath: str) -> None:
    """Saves off a copy of the given file to a <filename>.Versions folder.

    Args:
        filepath (str): The file to version.

    """

    if not os.path.exists(filepath):
        return

    dirname = os.path.dirname(filepath)

    filename, extension = os.path.splitext(os.path.basename(filepath))

    version_folder = os.path.join(dirname, (filename + ".Versions"))

    # create the version folder if it doesn't exist
    if not os.path.exists(version_folder):
        os.mkdir(version_folder)

    # The highest number plus one, not the count: deleting an old copy must never make the next one overwrite a newer one.
    pattern = re.compile(re.escape(filename) + r"_(\d+)" + re.escape(extension))
    numbers = [int(match.group(1)) for match in map(pattern.fullmatch, os.listdir(version_folder)) if match]
    num_versions = max(numbers, default=0)

    version_filename = os.path.join(
        version_folder, "{0}_{1:04d}{2}".format(filename, (num_versions + 1), extension)
    )

    shutil.copy(filepath, version_filename)

    log.info("Versioned file to {0}".format(version_filename))
