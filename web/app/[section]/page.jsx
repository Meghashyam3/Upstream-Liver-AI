import Site,{titles} from "../public-site/site";
export const dynamicParams=false;
export function generateStaticParams(){return Object.keys(titles).map(section=>({section}))}
export async function generateMetadata({params}){return {title:titles[(await params).section]+" | Upstream"}}
export default async function Page({params}){return <Site section={(await params).section}/>}