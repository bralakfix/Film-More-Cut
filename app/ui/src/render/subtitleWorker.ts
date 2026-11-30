// Trabajador de la vista previa de subtítulos: el de JASSUB, con los lienzos sin `desynchronized` (el parche se importa
// primero para que se aplique antes de que JASSUB cree sus contextos).
import './subtitleWorkerPatch'
import 'jassub/dist/worker/worker.js'
