-- Auto Marketplace en Supabase. Solo la clave secreta (servidor y PC) puede leer o escribir:
-- RLS activado SIN políticas = anon y authenticated no ven nada.
create table if not exists documentos (
  clave       text primary key,          -- ej. prendas/20261112-132020-fd226d/prenda.json, config.json, mensajes/salida.json
  datos       jsonb not null,
  actualizado timestamptz not null default now()
);
create table if not exists candados (
  clave text primary key,
  dueno text not null,
  hasta timestamptz not null
);
create table if not exists tareas (
  id      bigint generated always as identity primary key,
  args    jsonb not null,                -- ["publicar_marketplace.py", "--ids", "..."]
  consola boolean not null default false,
  estado  text not null default 'pendiente',  -- pendiente | lanzada | rechazada
  creado  timestamptz not null default now(),
  tomado  timestamptz,
  detalle text not null default ''
);
create index if not exists tareas_pendientes on tareas (estado, id);

alter table documentos enable row level security;
alter table candados   enable row level security;
alter table tareas     enable row level security;
revoke all on documentos, candados, tareas from anon, authenticated;

create or replace function tomar_candado(p_clave text, p_dueno text, p_segundos int)
returns boolean language plpgsql security definer set search_path = public as $$
begin
  delete from candados where clave = p_clave and hasta < now();
  insert into candados (clave, dueno, hasta) values (p_clave, p_dueno, now() + make_interval(secs => p_segundos));
  return true;
exception when unique_violation then
  return false;
end $$;
revoke execute on function tomar_candado(text, text, int) from public, anon, authenticated;

insert into storage.buckets (id, name, public) values ('fotos', 'fotos', false) on conflict (id) do nothing;
