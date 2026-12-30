// 看板里几个固定位置用哪张表哪一列（config/site/roles.json，随 _site/index.json 带来），和认列名的几条规矩。
// 库里有两套列名：规范层照万得（S_INFO_WINDCODE、TRADE_DT），贴源层照来源（ts_code、trade_date）。认列名都到这里来，别处不写死。
// 不碰页面（node 里也能用）。
export const R = { books: {}, yoy: {}, keys: [], summed: [], still: [] }
export const setRoles = r => Object.assign(R, r ?? {})

/** 每行都带的几列：哪来的、什么时候抓的、什么时候转进来的。不是业务数据，默认不取、不列。 */
const TECH = new Set(['SRC_API', 'SRC_FETCH_TIME', 'DB_LOAD_TIME', 'CHANGE_FLAG'])
export const isTech = c => TECH.has(c) || c.startsWith('_')
/** 来源后来撤掉的行：还留在表里，看数、取数都不要。 */
export const GONE = { CHANGE_FLAG: { not: ['来源撤掉'] } }
/** 结构里留了位置、来源里没有这个数的列。 */
export const isEmpty = f => f?.how === '暂无'
/** 这一列放的是不是日期（放的是不是八位数另看）。 */
export const isDate = c => /date|days$|_dt$|_DT\d?$|DATE|_DAYS$|PERIOD$|^WORKING_|_ENDDT$/.test(c)
/** 这一列是不是报告期：财报表里写成「三季报」。 */
export const isTerm = c => c === 'end_date' || c === 'REPORT_PERIOD' || c === 'S_PROFITNOTICE_PERIOD'
/** 公告日、标识、类型编号这些：别的列不够时才列出来。 */
export const isSoft = c => /_date$|_dt$|_flag$|_type$|^is_|DATE\d?$|_DT\d?$|FLAG$|^IS_|CRNCY_CODE|CURRENCY_CODE|_TYPE$|TYPE_?CODE$|STATUSCODE$|_ID$|INNERCODE$|OUTERCODE$/i.test(c)
/** 说代码叫什么的那一列：各表叫法不一样，排在前面的先用。 */
export const NAMED = ['name', 'ts_name', 'etf_name', 'csname', 'indx_csname', 'industry_name', 'contract_name', 'underlying_name', 'undl_name', 'fut_name',
  'S_INFO_NAME', 's_info_name', 'F_INFO_NAME', 'F_INFO_SHORTNAME', 'INDUSTRIESNAME', 'SW_INDUSTRIES_NAME', 'INDICATOR_NAME']
/** 里面放着另一只证券代码的列（基金持仓里「哪只股票」、指数成分）：写名字，代码跟在后面。 */
export const MATE = new Set(['symbol', 'con_code', 'S_INFO_STOCKWINDCODE', 'S_CON_WINDCODE', 'S_INFO_INDEXWINDCODE', 'FS_MAPPING_WINDCODE'])
/** 代码、简称的另一种写法，已经写在行头了，不再单列。 */
export const isAlias = c => /^(name|symbol|ts_code|S_INFO_CODE|S_INFO_NAME|WIND_CODE|F_INFO_NAME|F_INFO_FRONT_CODE|F_INFO_BACKEND_CODE)$/i.test(c)

const FUND = /^(\d{6}\.OF|5\d{5}\.SH|1[568]\d{4}\.SZ)$/
export const isFund = code => FUND.test(code)
/** 代码的样子 → 去哪本名单里查名字。股票不在这里：名单早就在手上。 */
const SHAPES = [['sw', /\.SI$/], ['index', /^(000|9\d\d)\d{3}\.SH$|^(399|98\d)\d{3}\.SZ$|\.(CSI|CI|CNI|NH|MI|WI|SPI)$/], ['fund', FUND], ['hk', /^\d{4,5}\.HK$/], ['fut', /\.(SHF|DCE|ZCE|CZC|CFX|CFE|INE|GFE|GFEX)$/]]
/** 这张表的代码要去哪几本名单里查名字（Database.names）。 */
export function booksFor(id, codes) {
  if (/^(index_(daily|weekly|monthly|dailybasic|weight)|idx_|ci_daily|ci_index_weight|fut_index)|^(AIndex|HKIndex|CBIndex|FIndex|CFutureIndex|EA_AIndex|EA_GlobalIndex)/.test(id)) return ['index', ...(codes.some(c => /\.SI$/.test(c)) ? ['sw'] : [])]
  if (/^(ths_|moneyflow_ind_ths)/.test(id)) return ['ths']
  if (/^(fut_|ft_)/.test(id) && !/holding|wsr|trade_cal/.test(id)) return ['fut']
  if (/^EA_Macro/.test(id)) return ['macro']
  return SHAPES.filter(([, re]) => codes.some(c => re.test(c))).map(x => x[0]).filter(b => R.books[b])
}
