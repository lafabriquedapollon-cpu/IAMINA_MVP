// Product business payload v1 reader. No admission, key or storage operation.
const refused = () => new Error('D1_JOURNAL_BUSINESS_PAYLOAD_REFUSED');
const require = ok => { if (!ok) throw refused(); };
const object = value => value !== null && typeof value === 'object' &&
  !Array.isArray(value) &&
  (Object.getPrototypeOf(value) === Object.prototype ||
    Object.getPrototypeOf(value) === null);
const keys = (value, expected) => object(value) &&
  Object.keys(value).length === expected.length &&
  expected.every(k => Object.hasOwn(value, k));
const uuid = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
const text = value => { require(typeof value === 'string'); return value; };
const bool = value => { require(typeof value === 'boolean'); return value; };
const nullable = (value, validate) => value === null ? null : validate(value);
const number = value => {
  require(typeof value === 'number' && Number.isFinite(value) &&
    !Object.is(value, -0) &&
    (!Number.isInteger(value) || Number.isSafeInteger(value)));
  return value;
};
const integer = value => { require(Number.isSafeInteger(value)); return number(value); };
const same = (a,b) => {
  if (Object.is(a,b)) return true;
  if (!object(a) || !object(b) || !keys(a,Object.keys(b))) return false;
  return Object.keys(b).every(k => same(a[k],b[k]));
};

function time(value) {
  require(keys(value,['epochMicros','isUtc']));
  const epochMicros = text(value.epochMicros);
  require(/^-?(0|[1-9][0-9]*)$/.test(epochMicros) && epochMicros !== '-0' &&
    epochMicros.length <= 17);
  // Dart web integers can only round-trip this domain exactly. Retain the
  // original decimal string and flag; never infer timezone or truncate.
  const micros = BigInt(epochMicros);
  require(micros >= -9007199254740991n && micros <= 9007199254740991n);
  return {epochMicros,isUtc:bool(value.isUtc)};
}

export function normalizeJournalBusinessPayloadV1(value,{newEntry=false}={}) {
  require(keys(value,['version','metadata','evidence','context']) && value.version === 1);
  const m=value.metadata,e=value.evidence,c=value.context;
  require(keys(m,['clientUuid','createdAt','loggedAt','source','syncStatus']));
  require(keys(e,['originalRawValue','originalUnit','provenance']));
  require(keys(c,['insulinUnits','glycemicContext','mealType','mealDescription',
    'mealItemsJson','mealPortionsJson','fatigueLevel','isSick','isStressed',
    'isTired','isActive','ramadanMode','sleepQuality']));
  const clientUuid=text(m.clientUuid);
  require(uuid.test(clientUuid));
  const raw=number(e.originalRawValue),unit=nullable(e.originalUnit,text);
  const provenance=text(e.provenance),syncStatus=text(m.syncStatus);
  const explicit=provenance==='userEntered' && ['mg/dL','mmol/L'].includes(unit) &&
    raw>0 && Number.isFinite(raw*(unit==='mmol/L'?18.01559:1));
  const legacy=provenance==='legacyUnknown' && unit===null;
  // A source/status is metadata, never authority or proof of clinical origin.
  require(explicit||legacy);
  require((!newEntry&&syncStatus!=='d5_candidate_local')||explicit);
  const out={
    version:1,
    metadata:{clientUuid,createdAt:time(m.createdAt),
      loggedAt:nullable(m.loggedAt,time),source:text(m.source),syncStatus},
    evidence:{originalRawValue:raw,originalUnit:unit,provenance},
    context:{insulinUnits:nullable(c.insulinUnits,number),
      glycemicContext:nullable(c.glycemicContext,text),mealType:nullable(c.mealType,text),
      mealDescription:nullable(c.mealDescription,text),mealItemsJson:nullable(c.mealItemsJson,text),
      mealPortionsJson:nullable(c.mealPortionsJson,text),fatigueLevel:nullable(c.fatigueLevel,integer),
      isSick:bool(c.isSick),isStressed:bool(c.isStressed),isTired:bool(c.isTired),
      isActive:bool(c.isActive),ramadanMode:bool(c.ramadanMode),
      sleepQuality:nullable(c.sleepQuality,text)},
  };
  require(same(value,out)&&same(out,JSON.parse(JSON.stringify(out))));
  return out;
}
