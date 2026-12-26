"""The « schéma animé » edit: one diagram filmed by a camera (#510 to #517).

Importing this package loads neither NumPy nor OpenCV: only its submodules do, in the worker.
"""

#: Bump it for any change that alters an image: it will enter the cache key of the rendered video.
ENGINE_VERSION = 2
