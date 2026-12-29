const { test } = require("node:test");
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const normalize = require("./helpers/source.cjs");
const source = file => normalize(fs.readFileSync(path.join(__dirname, "../../frontend-ssalfer/js", file + ".js"), "utf8"));

function section(file, start, end) {
    const js = source(file);
    const a = js.indexOf(start), b = js.indexOf(end, a);
    assert.ok(a >= 0 && b > a);
    return js.slice(a, b);
}

for (const name of ["Cambios", "Accesos"]) {
    test("Auditoría " + name + " conserva el último filtro frente a respuestas y errores tardíos", async () => {
        const key = name.toLowerCase();
        const pending = [], errors = [], renders = [];
        const ctx = vm.createContext({
            window: { AuditoriaAPI: {
                ["listar" + name]: params => new Promise((resolve, reject) => pending.push({params, resolve, reject}))
            }},
            ["parametros" + name]: () => ({skip: ctx.state.skip, limit: ctx.state.limit}),
            ["render" + name]: () => renders.push(ctx.state.items[0]),
            limpiarError() {}, mostrarError: e => errors.push(e), el: {},
            actualizarPaginacion() {}, estadoCargaTabla() {}
        });
        vm.runInContext(section("auditoria", "const estado =", "const el =") +
            section("auditoria", "async function cargarCambios()", "function cambiarPestana(") +
            "\nthis.state = estado." + key, ctx);
        const load = ctx["cargar" + name];
        ctx.state.skip = 50;
        const old = load();
        ctx.state.skip = 0;
        const middle = load();
        ctx.state.limit = 100;
        const latest = load();
        assert.deepEqual(pending.map(p => p.params.skip), [50, 0, 0]);
        pending[1].reject(new Error("anterior"));
        await middle;
        assert.equal(ctx.state.cargando, true);
        pending[2].resolve({total: 7, items: ["actual"]});
        await latest;
        pending[0].resolve({total: 60, items: ["anterior"]});
        await old;
        assert.deepEqual(renders, ["actual"]);
        assert.deepEqual(errors, []);
        assert.equal(ctx.state.total, 7);
        assert.equal(ctx.state.cargando, false);
        const failed = load();
        pending[3].reject(new Error("vigente"));
        await failed;
        assert.equal(errors[0].message, "vigente");
        assert.equal(ctx.state.total, 0);
    });
}

for (const size of [0, 99, 100, 101, 200, 201, 401]) {
    test("Núcleos completos y en orden con " + size + " registros", async () => {
        const ids = Array.from({length: size}, (_, i) => i + 1);
        const calls = [];
        const ctx = vm.createContext({window: {ClienteAPI: {get: async url => {
            calls.push(url);
            const query = new URL(url, "http://local").searchParams;
            const skip = Number(query.get("skip"));
            return ids.slice(skip, skip + Number(query.get("limit") || 100));
        }}}});
        vm.runInContext(source("api/nucleos"), ctx);
        const api = ctx.window.NucleosAPI;
        assert.deepEqual([...await api.listar()], ids);
        assert.deepEqual([...await api.listarPorProyecto(17)], ids);
        assert.deepEqual(calls, ["/nucleos", "/proyectos/17/nucleos"].flatMap(route =>
            Array.from({length: Math.floor(size / 200) + 1}, (_, i) => route + "?skip=" + (200*i) + "&limit=200")));
    });
}

test("Selector del mapa y barra lateral comparten la lectura inicial y permiten reintentar", async () => {
    const paths = [];
    const data = Array.from({length: 401}, (_, i) => ({id_proyecto: i + 1}));
    const ctx = vm.createContext({URLSearchParams, proyectoPorId: new Map(), llenarSelectorProyectos() {},
        window: {ClienteAPI: {get: async url => {
            paths.push(url);
            if (paths.length === 1) throw Error("temporal");
            const skip = Number(new URL(url, "http://local").searchParams.get("skip"));
            return data.slice(skip, skip + 200);
        }}}});
    vm.runInContext(source("api/proyectos") + "\nlet proyectos;\n" +
        section("mapa", "async function cargarProyectos()", "function enlazarSelector("), ctx);
    const api = ctx.window.ProyectosAPI;
    await assert.rejects(ctx.cargarProyectos(), /temporal/);
    const [sidebar] = await Promise.all([api.listarInicial(), ctx.cargarProyectos()]);
    assert.deepEqual([...ctx.proyectoPorId.values()], [...sidebar]);
    assert.equal(sidebar[0].id_proyecto, 401);
    assert.equal(ctx.proyectoPorId.size, 401);
    assert.equal(paths.length, 4);
    await api.listar();
    assert.equal(paths.length, 7);
});

test("Auditoría reutiliza los proyectos de la barra lateral", async () => {
    const paths = [];
    const ctx = vm.createContext({URLSearchParams, window: {
        UsuariosAPI: {listar: async () => []},
        NucleosAPI: {listar: async () => assert.fail("No descargar el catálogo completo")},
        ClienteAPI: {get: async url => {
            paths.push(url);
            return [{id_proyecto: 1}];
        }}
    }});
    vm.runInContext(source("api/proyectos"), ctx);
    const sidebar = await ctx.window.ProyectosAPI.listarInicial();
    const filters = section("auditoria", "const [usuarios, proyectos]", "try{(await window.CatalogosAPI");
    const projects = await vm.runInContext("(async () => {" + filters + "return proyectos;})()", ctx);
    assert.deepEqual(projects, sidebar);
    assert.deepEqual(paths, ["/proyectos?skip=0&limit=200"]);
});

async function vistaGIS(n, {fallos = false, cancelar = false} = {}) {
    const llamadas = [];
    let vigente = true, activas = 0, maximo = 0;
    const filas = Array.from({length:n}, (_, i) => ({
        id_importacion_feature: i+1, indice_feature:i, estado_conciliacion:"candidato",
        atributos_originales:{nombre:"Parcela "+(i+1)}
    }));
    if (fallos) filas.push({estado_conciliacion:"ambiguo"}, {estado_conciliacion:"sin_coincidencia"},
                           {estado_conciliacion:"confirmado",estado:"error"});
    const window = {ClienteAPI:{async get(url) {
        llamadas.push(url);
        const {pathname,searchParams:p} = new URL(url,"https://local.invalid");
        if (pathname === "/importaciones/7") return {id_proyecto:8,tipo_objetivo:"parcela",activo:false};
        if (pathname.endsWith("/features")) {
            const i = Number(p.get("skip"));
            return {data:filas.slice(i,i+Number(p.get("limit"))),headers:{"x-total-count":String(filas.length)}};
        }
        const ids = p.getAll("id_feature").map(Number);
        maximo = Math.max(maximo, ++activas);
        await new Promise(resolve=>setImmediate(resolve));
        activas--;
        if (cancelar) vigente = false;
        if (fallos && ids[0]===101) throw Error("Lote fallido");
        return ids.reverse().filter(id=>!fallos || id!==2).map(id=>({
            type:"Feature",id,properties:{},geometry:fallos && id===1 ? null : {type:"Point",coordinates:[id,0]}
        }));
    }}};
    const ctx = vm.createContext({window,URLSearchParams});
    for (const file of ["api/geoespacial","utils/mapaConciliacion"]) vm.runInContext(source(file),ctx);
    const resultado = await window.SSALFER_MAPA_CONCILIACION.coincidencias(7,8,()=>vigente,{incluir_inactivas:true});
    return {llamadas,resultado,maximo};
}

test("Vista GIS de 1000 elementos usa 10 lotes y conserva la asociación por ID", async () => {
    const {llamadas,resultado,maximo} = await vistaGIS(1000);
    assert.equal(llamadas.length,16);
    assert.equal(maximo,2);
    assert.ok(llamadas.every(url=>url.includes("incluir_inactivas=true")));
    assert.equal(llamadas.filter(url=>url.includes("/features/geometrias?") &&
        new URL(url,"https://local.invalid").searchParams.getAll("id_feature").length===100).length,10);
    assert.equal(resultado.inactiva,true);
    assert.equal(resultado.geo.features.length,1000);
    assert.equal(resultado.fallidos,0);
    for(const f of resultado.geo.features) assert.equal(f.properties.nombre,"Parcela "+f.id);
});

test("Vista GIS cuenta ausentes, nulas y errores por lote sin perder las demás", async () => {
    const {resultado} = await vistaGIS(201,{fallos:true});
    assert.equal(resultado.geo.features.length,99);
    assert.equal(resultado.fallidos,102);
    assert.equal(resultado.sin,1);
    assert.equal(resultado.ambiguos,1);
    assert.ok(resultado.geo.features.some(f=>f.id===201));
});

test("Vista GIS descarta resultados al cambiar de proyecto y evita lotes vacíos", async () => {
    const {llamadas,resultado} = await vistaGIS(501,{cancelar:true});
    assert.equal(resultado,null);
    assert.equal(llamadas.filter(url=>url.includes("/geometrias?")).length,2);
    assert.equal((await vistaGIS(0)).llamadas.length,2);
});

test("Auditoría conserva páginas vacías, permite actualizar y reintenta tras un error", async () => {
    let cambios = 0, accesos = 0, errores = 0;
    const ctx = vm.createContext({
        el: {tabs:[], panelCambios:{}, panelAccesos:{}},
        window: {AuditoriaAPI:{
            listarCambios: async () => { cambios++; return {total:0, items:[]}; },
            listarAccesos: async () => {
                if (++accesos === 1) throw Error("fallo");
                return {total:0, items:[]};
            }
        }},
        parametrosCambios() {}, parametrosAccesos() {}, limpiarError() {}, mostrarError() { errores++; },
        actualizarPaginacion() {}, estadoCargaTabla() {}, renderCambios() {}, renderAccesos() {}
    });
    vm.runInContext(section("auditoria", "const estado =", "const el =") +
        section("auditoria", "async function cargarCambios()", "function textoValor("), ctx);
    await ctx.cargarCambios();
    for (const tab of ["accesos","cambios","accesos","cambios","accesos"]) {
        ctx.cambiarPestana(tab);
        await new Promise(resolve => setImmediate(resolve));
    }
    assert.deepEqual([cambios, accesos, errores], [1,2,1]);
    await ctx.cargarCambios();
    await ctx.cargarAccesos();
    assert.deepEqual([cambios, accesos], [2,3]);
});

test("Auditoría busca por páginas, distingue homónimos y descarta respuestas obsoletas", async () => {
    const nodes = new Map(), requests = [];
    let timer;
    function node(id) {
        if (!nodes.has(id)) nodes.set(id, {
            value:"", options:[], on:{},
            addEventListener(k, fn) {this.on[k]=fn;},
            setCustomValidity(s) {this.validity=s;},
            replaceChildren(...items) {this.options=items;this.value="";},
            add(item) {this.options.push(item);}
        });
        return nodes.get(id);
    }
    const ctx = vm.createContext({
        URLSearchParams, AbortController,
        document:{getElementById:node}, el:{formCambios:node("form")},
        Option:class { constructor(text,value) {Object.assign(this,{text,value});} },
        setTimeout(fn){timer=fn;}, clearTimeout(){timer=null;},
        window:{ClienteAPI:{get:(path,options)=>new Promise(resolve=>requests.push({path,options,resolve}))}}
    });
    vm.runInContext(source("api/auditoria"),ctx);
    vm.runInContext(section("auditoria","function etiquetaNucleo(", "async function cargarFiltrosHumanos()") +
        "iniciarBuscadorNucleos();",ctx);
    const campo=node("buscarNucleo"), lista=node("cambiosNucleo");
    const type=text=>{campo.value=text;campo.on.input();};
    type("a");type("b");
    assert.equal(requests.length,0);
    const old=timer();
    type("Nombre & clave");
    const last=timer();
    assert.ok(requests[0].options.signal.aborted);
    assert.equal(requests[1].path,"/auditoria/nucleos?q=Nombre+%26+clave&skip=0&limit=30");
    const local={id_nucleo:7,nombre_nucleo:"Ejido",municipio:"M",entidad:"E"};
    requests[1].resolve({items:[local,{...local,id_nucleo:8,id_nucleo_fuente:"RAN-8"}],mas:true});
    await last;
    requests[0].resolve({items:[],mas:false});
    await old;
    assert.equal(lista.options.length,3);
    assert.match(lista.options[1].text,/Ejido · M, E · ID 7/);
    assert.match(lista.options[2].text,/RAN-8 · ID 8/);
    assert.equal(lista.options[2].value,"8");
    node("nucleosSiguiente").on.click();
    const next=timer();
    assert.match(requests[2].path,/skip=30&limit=30$/);
    node("form").on.reset();
    requests[2].resolve({items:[local],mas:false});
    await next;
    assert.equal(lista.options.length,1);
    assert.ok(lista.disabled);
    assert.equal(campo.validity,"");
});
