import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router";

import type { components } from "@/api/schema";
import { Skeleton } from "@/components/ui/states";
import { destinationsQuery, type TourCardData, tourRowQuery } from "@/features/tours/api";
import { PHOTO_SIZES } from "@/features/tours/components/photo-sizes";
import { TourPhoto } from "@/features/tours/components/TourPhoto";
import { toursPath } from "@/features/tours/paths";
import { countryName } from "@/lib/format";

import { HomeSection } from "./HomeSection";
import { DESTINATIONS_ID } from "./titles";

type Destination = components["schemas"]["DestinationOut"];

const TILES = 4;
const LINKS = 8;

/* The first place is the widest. On phones it has a row of its own, and so has a last one that
   would otherwise leave a gap. */
const ROW = "grid grid-cols-2 gap-3 lg:flex lg:gap-5";
const TILE =
  "relative isolate flex h-48 flex-col justify-end overflow-hidden rounded-[20px] lg:h-85";
const PLACE_IN_ROW = "first:col-span-2 last:even:col-span-2 min-w-0 lg:flex-1 lg:first:flex-2";

/**
 * Places to go. Destinations have no photos of their own, so each shows one of a tour there: of
 * the `tours` the page has anyway, or else of the most popular tour of that place.
 */
export function Destinations({ tours }: { tours: TourCardData[] | undefined }) {
  const destinations = useQuery(destinationsQuery);
  // The page is complete without them, so a failure only leaves them out.
  if (destinations.data ? destinations.data.length === 0 : destinations.isError)
    return <div id={DESTINATIONS_ID} />;

  // Places we have a photo of come first. So this waits for the tours, and nothing moves later.
  const places =
    tours &&
    destinations.data
      ?.map((destination) => ({
        destination,
        photo: tours.find((tour) => tour.destination.slug === destination.slug && tour.cover_image)
          ?.cover_image,
      }))
      .sort((a, b) => Number(Boolean(b.photo)) - Number(Boolean(a.photo)));
  const tiles = places?.slice(0, TILES);
  const others = places?.slice(TILES, TILES + LINKS) ?? [];
  return (
    <HomeSection id={DESTINATIONS_ID} title="Where do you want to go?">
      <ul className={ROW}>
        {tiles
          ? tiles.map(({ destination, photo }) => (
              <li key={destination.id} className={PLACE_IN_ROW}>
                <Tile destination={destination} photo={photo} />
              </li>
            ))
          : [0, 1, 2, 3].map((i) => (
              <li key={i} className={PLACE_IN_ROW}>
                <Skeleton className="h-48 rounded-[20px] lg:h-85" />
              </li>
            ))}
      </ul>
      {others.length ? (
        <ul className="mt-5 flex flex-wrap gap-2.5">
          {others.map(({ destination: { id, slug, name } }) => (
            <li key={id}>
              <Link
                to={toursPath({ destination: slug })}
                className="inline-flex min-h-11 items-center rounded-full border border-input px-4 text-sm font-semibold text-primary transition-colors hover:border-primary hover:bg-primary-soft focus-visible:outline-2 focus-visible:outline-offset-2"
              >
                {name}
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
    </HomeSection>
  );
}

function Tile({
  destination: { slug, name, country_code },
  photo,
}: {
  destination: Destination;
  photo: TourCardData["cover_image"] | undefined;
}) {
  const popular = useQuery({
    ...tourRowQuery({ destination: slug, sort: "popularity", limit: 1 }),
    enabled: !photo,
  });
  return (
    <Link
      to={toursPath({ destination: slug })}
      className={`${TILE} group text-white focus-visible:outline-2 focus-visible:outline-offset-2`}
    >
      <TourPhoto
        photo={photo ?? popular.data?.[0]?.cover_image}
        sizes={PHOTO_SIZES.destination}
        alt=""
        className="absolute inset-0 -z-20 transition-transform duration-300 group-hover:scale-[1.03]"
      />
      {/* The shade grows with the name, which stays readable on a white photo. */}
      <span className="bg-linear-to-t from-[rgb(0_24_48/0.88)] via-[rgb(0_24_48/0.66)] via-65% to-transparent px-4.5 pt-14 pb-4">
        <span className="block text-xl leading-tight font-bold wrap-anywhere">{name}</span>{" "}
        <span className="block text-sm">{countryName(country_code)}</span>
      </span>
    </Link>
  );
}
