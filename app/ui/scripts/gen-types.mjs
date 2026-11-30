// Genera tipos TypeScript desde los JSON Schema de /schemas (fuente única, ADR-14).
// Las referencias entre esquemas se resuelven localmente: nunca se descarga nada.
import { compile } from 'json-schema-to-typescript'
import { readFileSync, readdirSync, writeFileSync, mkdirSync } from 'node:fs'
import { join, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const schemasDir = join(here, '..', '..', '..', 'schemas')
const outDir = join(here, '..', 'src', 'api', 'generated')
const BASE = 'https://vedit.local/schemas/'

const schemas = Object.fromEntries(
  readdirSync(schemasDir)
    .filter((f) => f.endsWith('.schema.json'))
    .map((f) => [f, JSON.parse(readFileSync(join(schemasDir, f), 'utf8'))]),
)

// Resolver propio: cualquier $ref a otro esquema (relativo o por $id) se lee de disco.
const localResolver = {
  order: 1,
  canRead: (file) => file.url.startsWith(BASE) || file.url.endsWith('.schema.json'),
  read: (file) => {
    const name = file.url.split('/').pop().split('#')[0]
    if (!schemas[name]) throw new Error(`Esquema desconocido: ${file.url}`)
    return JSON.stringify(schemas[name])
  },
}

const banner = '/* Archivo generado por scripts/gen-types.mjs a partir de /schemas. No editar a mano. */'
mkdirSync(outDir, { recursive: true })
const targets = ['capability', 'modules', 'plugin-manifest', 'project', 'job', 'edit-plan']
for (const name of targets) {
  const file = `${name}.schema.json`
  const ts = await compile(schemas[file], schemas[file].title ?? name, {
    bannerComment: banner,
    cwd: schemasDir,
    declareExternallyReferenced: true,
    $refOptions: { resolve: { file: false, http: false, local: localResolver } },
  })
  writeFileSync(join(outDir, `${name}.ts`), ts)
  console.log(`tipos generados: ${name}.ts`)
}
