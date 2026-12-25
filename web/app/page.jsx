import Entry from "./entry";
import Site from "./public-site/site";
export const metadata = {
  title: "Upstream | Explore liver CT scans",
  description:
    "See how researchers outline the liver, review possible lesions and explore CT scans in 2D and 3D.",
};
export default function Page() {
  return (
    <Entry>
      <Site section="home" />
    </Entry>
  );
}
